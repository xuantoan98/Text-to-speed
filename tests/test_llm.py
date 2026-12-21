"""Tests for the VAI-1.3 text normalization layer, against a mock VAI server.

    .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

from llm.normalize import TextNormalizer, needs_normalization, validate_paragraphs  # noqa: E402
from llm.router import Router  # noqa: E402

KEY = "sk-test-secret-123"


class MockVai:
    """Queue of replies for /chat/completions. Each item: dict (chat reply), int (HTTP status) or 'sleep'."""

    def __init__(self) -> None:
        self.queue: list = []
        self.health_status = 200
        self.requests: list[dict] = []
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def _send(self, status: int, body: dict) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                mock.requests.append({"path": self.path, "auth": self.headers.get("Authorization")})
                self._send(mock.health_status, {"data": [{"id": "VAI-1.3"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                mock.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                item = mock.queue.pop(0) if mock.queue else 500
                if item == "sleep":
                    threading.Event().wait(1.5)
                    try:
                        self._send(200, {})
                    except OSError:  # client already timed out
                        pass
                    return
                if isinstance(item, int):
                    return self._send(item, {"error": "x"})
                self._send(200, item)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def chats(self) -> list[dict]:
        return [r for r in self.requests if r["path"].endswith("/chat/completions")]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def reply(paragraphs, finish="stop"):
    content = paragraphs if isinstance(paragraphs, str) else json.dumps({"paragraphs": paragraphs}, ensure_ascii=False)
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}


class Base(unittest.TestCase):
    enabled = True

    def setUp(self) -> None:
        self.mock = MockVai()
        self.root = Path(tempfile.mkdtemp())
        shutil.copytree(APP_DIR / "prompts", self.root / "prompts")
        (self.root / "config").mkdir()
        routing = json.loads((APP_DIR / "config" / "llm-routing.json").read_text())
        routing["enabled"] = self.enabled
        routing["providers"]["vai"]["timeoutMs"] = 1000
        (self.root / "config" / "llm-routing.json").write_text(json.dumps(routing))
        self.env = {"VAI_BASE_URL": self.mock.url, "VAI_API_KEY": KEY, "VAI_MODEL": "VAI-1.3"}
        self.log = self.root / "logs" / "llm-usage.jsonl"

    def tearDown(self) -> None:
        self.mock.close()
        shutil.rmtree(self.root)

    def normalizer(self, env=None) -> TextNormalizer:
        router = Router(self.root, env=self.env if env is None else env, log_file=self.log, backoff_s=0.01)
        return TextNormalizer(self.root, router=router)

    def set_routing(self, **changes) -> None:
        path = self.root / "config" / "llm-routing.json"
        routing = json.loads(path.read_text())
        routing.update(changes)
        path.write_text(json.dumps(routing))


SRC = "Chị Hà gửi $80,000 về Q.7 năm 2019.\n\nBà Tám nói: con đừng lo."
GOOD = ["Chị Hà gửi tám mươi nghìn đô la về quận bảy năm hai nghìn không trăm mười chín.",
        "Bà Tám nói: con đừng lo."]


class Disabled(Base):
    enabled = False

    def test_routing_disabled_reads_original_and_sends_nothing(self):
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(res["text"], SRC)
        self.assertEqual(res["reason"], "llm-routing disabled")
        self.assertEqual(self.mock.requests, [])


class Routing(Base):
    def test_missing_env_falls_back_without_request(self):
        res = self.normalizer(env={}).normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertIn("config", res["reason"])
        self.assertEqual(self.mock.requests, [])

    def test_health_failure_falls_back(self):
        self.mock.health_status = 503
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertIn("fallback: VAI unavailable", res["reason"])
        self.assertEqual(self.mock.chats(), [])

    def test_task_routed_to_none(self):
        self.set_routing(tasks={"textNormalize": "none"})
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(self.mock.requests, [])

    def test_mode_off_skips_vai(self):
        res = self.normalizer().normalize(SRC, mode="off")
        self.assertEqual(res["text"], SRC)
        self.assertEqual(self.mock.requests, [])

    def test_health_is_cached(self):
        n = self.normalizer()
        self.mock.queue = [reply(GOOD), reply(["Một.", "Hai."])]
        n.normalize(SRC)
        n.normalize("1.\n\n2.")
        self.assertEqual(sum(1 for r in self.mock.requests if r["path"].endswith("/models")), 1)


class Normalize(Base):
    def test_success_replaces_text_and_logs_without_key(self):
        self.mock.queue = [reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "vai")
        self.assertTrue(res["changed"])
        self.assertEqual(res["text"], "\n\n".join(GOOD))
        self.assertEqual(res["corrections"], 0)
        chat = self.mock.chats()[0]
        self.assertEqual(chat["auth"], f"Bearer {KEY}")
        self.assertEqual(chat["body"]["model"], "VAI-1.3")
        self.assertEqual(chat["body"]["response_format"], {"type": "json_object"})
        self.assertIn("$80,000", chat["body"]["messages"][1]["content"])
        log = self.log.read_text()
        self.assertNotIn(KEY, log)
        self.assertEqual(json.loads(log.splitlines()[-1])["status"], "ok")

    def test_json_in_code_fence_is_accepted(self):
        self.mock.queue = [reply("```json\n" + json.dumps({"paragraphs": GOOD}, ensure_ascii=False) + "\n```")]
        self.assertEqual(self.normalizer().normalize(SRC)["provider"], "vai")

    def test_leftover_digits_trigger_correction(self):
        bad = ["Chị Hà gửi 80,000 đô la về quận bảy năm hai nghìn không trăm mười chín.", GOOD[1]]
        self.mock.queue = [reply(bad), reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["corrections"], 1)
        self.assertEqual(res["text"], "\n\n".join(GOOD))
        fix_msg = self.mock.chats()[1]["body"]["messages"][-1]["content"]
        self.assertIn("còn chữ số", fix_msg)

    def test_rewritten_content_is_never_read(self):
        # each round loses a different original word, so no early stop: all 3 rounds run
        rewritten = ["Chị Hà chuyển tám mươi nghìn đô la cho mẹ năm hai nghìn không trăm mười chín.", GOOD[1]]
        rewritten2 = ["Chị Hà gửi tám mươi nghìn đô la cho mẹ ở quận bảy năm hai nghìn không trăm mười chín.", GOOD[1]]
        rewritten3 = ["Chị Hà đem tám mươi nghìn đô la về quận bảy năm hai nghìn không trăm mười chín.", GOOD[1]]
        self.mock.queue = [reply(rewritten), reply(rewritten2), reply(rewritten3)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(res["text"], SRC)
        self.assertEqual(len(self.mock.chats()), 3)
        self.assertTrue(any("mất hoặc đổi từ gốc" in p for p in res["problems"]))

    def test_no_progress_stops_early(self):
        bad = ["Chị Hà gửi $80,000 về Q.7 năm 2019.", GOOD[1]]
        self.mock.queue = [reply(bad), reply(bad), reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(len(self.mock.chats()), 2)

    def test_only_soft_issues_left_keeps_vai_text(self):
        lost_comma = [GOOD[0], "Bà Tám nói: con đừng lo"]
        self.mock.queue = [reply(lost_comma), reply(lost_comma)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "vai")
        self.assertEqual(res["text"], "\n\n".join(lost_comma))
        self.assertTrue(res["problems"][0].startswith("[ngắt nghỉ]"))

    def test_hard_and_soft_issues_fall_back(self):
        bad = ["Chị Hà gửi tám mươi nghìn đô la về quận bảy năm một nghìn chín trăm mười chín.", "Bà Tám nói con đừng lo."]
        self.mock.queue = [reply(bad), reply(bad)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(res["text"], SRC)

    def test_paragraph_count_mismatch(self):
        self.mock.queue = [reply([GOOD[0] + " " + GOOD[1]]), reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["corrections"], 1)
        self.assertIn("phải đúng 2", self.mock.chats()[1]["body"]["messages"][-1]["content"])

    def test_truncated_reply_triggers_correction(self):
        self.mock.queue = [reply(GOOD, finish="length"), reply(GOOD)]
        self.assertEqual(self.normalizer().normalize(SRC)["corrections"], 1)

    def test_cache_avoids_second_request(self):
        n = self.normalizer()
        self.mock.queue = [reply(GOOD)]
        first = n.normalize(SRC)
        second = n.normalize(SRC)
        self.assertEqual(first["text"], second["text"])
        self.assertEqual(len(self.mock.chats()), 1)

    def test_batches_fall_back_independently(self):
        self.set_routing(taskOptions={"textNormalize": {"maxBatchChars": 10}})
        self.mock.queue = [reply([GOOD[0]]), 400]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "vai")
        self.assertEqual(res["batches"], 2)
        self.assertEqual(res["fallback_batches"], 1)
        self.assertEqual(res["text"], GOOD[0] + "\n\n" + "Bà Tám nói: con đừng lo.")

    def test_skip_when_clean(self):
        self.set_routing(taskOptions={"textNormalize": {"skipWhenClean": True}})
        res = self.normalizer().normalize("Bà Tám nói: con đừng lo.")
        self.assertEqual(res["reason"], "nothing to normalize")
        self.assertEqual(self.mock.chats(), [])


class Retry(Base):
    def test_5xx_and_429_retried_then_success(self):
        self.mock.queue = [500, 429, reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "vai")
        self.assertEqual(len(self.mock.chats()), 3)

    def test_at_most_two_retries(self):
        self.mock.queue = [500, 500, 500, reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(len(self.mock.chats()), 3)
        self.assertTrue(res["problems"][0].startswith("server"))

    def test_401_not_retried(self):
        self.mock.queue = [401, reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "none")
        self.assertEqual(len(self.mock.chats()), 1)
        self.assertTrue(res["problems"][0].startswith("auth"))

    def test_timeout_retried(self):
        self.mock.queue = ["sleep", reply(GOOD)]
        res = self.normalizer().normalize(SRC)
        self.assertEqual(res["provider"], "vai")
        self.assertEqual(len(self.mock.chats()), 2)


class Validator(unittest.TestCase):
    def test_needs_normalization(self):
        for text in ["năm 1975", "TP.HCM", "giá $5", "25%", "USCIS gửi thư", "Q. 7"]:
            self.assertTrue(needs_normalization(text), text)
        for text in ["Bà Tám nói: con đừng lo.", "Chị Hà ở Houston."]:
            self.assertFalse(needs_normalization(text), text)

    def test_valid_output(self):
        self.assertEqual(validate_paragraphs(["Năm 1975."], {"paragraphs": ["Năm một nghìn chín trăm bảy mươi lăm."]}), [])

    def test_letters_inside_numbers_may_change(self):
        src = ["Bà gọi lúc 3h30 sáng, cách 5km."]
        dst = {"paragraphs": ["Bà gọi lúc ba giờ ba mươi sáng, cách năm ki lô mét."]}
        self.assertEqual(validate_paragraphs(src, dst), [])

    def test_wrong_number_reading_rejected(self):
        errs = validate_paragraphs(["Năm 2019, chị về."], {"paragraphs": ["Năm một nghìn chín trăm mười chín, chị về."]})
        self.assertTrue(any("đọc sai hoặc thiếu số: 2019" in e for e in errs), errs)

    def test_number_variants_accepted(self):
        src = ["Năm 2019, ngày 30/4, lúc 3h30, gửi 1.500 đô, rồi $80,000, gọi 0903123456."]
        dst = {"paragraphs": ["Năm hai ngàn mười chín, ngày ba mươi tháng tư, lúc ba giờ ba mươi, gửi một nghìn rưỡi đô, "
                              "rồi tám mươi nghìn đô la, gọi không chín không ba một hai ba bốn năm sáu."]}
        self.assertEqual(validate_paragraphs(src, dst), [])

    def test_dropped_comma_rejected(self):
        errs = validate_paragraphs(["Ở Q.7, TP.HCM, chị về."], {"paragraphs": ["Ở quận bảy Thành phố Hồ Chí Minh chị về."]})
        self.assertTrue(any("mất dấu phẩy" in e for e in errs), errs)

    def test_symbols_rejected(self):
        errs = validate_paragraphs(["a & b"], {"paragraphs": ["a & b"]})
        self.assertTrue(any("ký hiệu" in e for e in errs))

    def test_added_content_rejected(self):
        src = "Bà Tám nói: con đừng lo."
        dst = src + " Rồi bà kể thêm rất nhiều chuyện khác về những năm tháng xa xứ ở Mỹ."
        self.assertTrue(any("dài thêm" in e for e in validate_paragraphs([src], {"paragraphs": [dst]})))


class ServerIntegration(Base):
    """server.synthesize passes the normalized text to the TTS engine and reports it."""

    def test_synthesize_reads_normalized_text(self):
        import server

        spoken = []

        class FakeTts:
            def infer(self, **kw):
                spoken.append(kw["text"])
                return b""

            def save(self, audio, path):
                pass

        self.mock.queue = [reply(GOOD)]
        old_norm, old_get = server.NORMALIZER, server.RUNTIME.get
        server.NORMALIZER = self.normalizer()
        server.RUNTIME.get = lambda config: FakeTts()
        try:
            res = server.synthesize({"text": SRC, "emotion": "storytelling"}, {})
            off = server.synthesize({"text": SRC, "normalize": "off"}, {})
            preview = server.normalize_only({"text": SRC})
        finally:
            server.NORMALIZER, server.RUNTIME.get = old_norm, old_get
        self.assertEqual(spoken[0], "\n\n".join(GOOD))
        self.assertEqual(res["spoken_text"], "\n\n".join(GOOD))
        self.assertEqual(res["text_normalization"]["provider"], "vai")
        self.assertEqual(spoken[1], SRC)
        self.assertEqual(off["text_normalization"]["provider"], "none")
        self.assertEqual(preview["text"], "\n\n".join(GOOD))  # served from cache
        self.assertEqual(len(self.mock.chats()), 1)


if __name__ == "__main__":
    unittest.main()
