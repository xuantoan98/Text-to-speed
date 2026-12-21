"""Chuẩn hóa text bằng VAI-1.3 trước khi đưa vào VieNeu TTS.

VAI chỉ viết số, ký hiệu và viết tắt tiếng Việt thành chữ (và có thể thêm dấu ngắt nghỉ).
Mọi kết quả đều qua validate_paragraphs(); kết quả còn lỗi sau các vòng sửa thì KHÔNG dùng:
TTS đọc văn bản gốc. Khi routing tắt, VAI lỗi hoặc chưa cấu hình, TTS cũng đọc văn bản gốc.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from .router import Router
from .vai_provider import LlmError
from .vi_numbers import wrong_numbers

TASK = "textNormalize"
PROMPT_VERSION = "3"
SOFT = "[ngắt nghỉ] "  # lỗi chỉ ảnh hưởng chỗ ngắt hơi: còn sau các vòng sửa thì vẫn dùng kết quả
FORBIDDEN = set("$%&@#*_~|+=<>^\\/[]{}°€£¥")
SYSTEM = ("Bạn là bộ chuẩn hóa văn bản tiếng Việt cho máy đọc (TTS). Bạn chỉ viết lại số, ký hiệu và "
          "chữ viết tắt thành chữ, giữ nguyên mọi từ khác. Luôn trả lời bằng một object JSON.")

_WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", nfc(text)) if p.strip()]


def plain_words(text: str) -> list[str]:
    """Ordinary words that must survive normalization: all-lowercase letter tokens, taken only from
    tokens VAI is not allowed to rewrite (the 'h' in '3h30' or 'km' in '5km' may disappear)."""
    out = []
    for tok in nfc(text).split():
        core = tok.strip(".,;:!?…\"'“”‘’()")
        if core and core in _expandable_set(tok):
            continue
        out.extend(w for w in _WORD_RE.findall(tok) if w == w.lower())
    return out


def _expandable_set(tok: str) -> set[str]:
    return set(expandable_tokens(tok))


def all_words(text: str) -> list[str]:
    return _WORD_RE.findall(nfc(text))


def expandable_tokens(text: str) -> list[str]:
    """Tokens VAI is allowed to rewrite: numbers, symbols, upper-case or dotted abbreviations."""
    out = []
    for tok in nfc(text).split():
        core = tok.strip(".,;:!?…\"'“”‘’()")
        if not core:
            continue
        if (any(c.isdigit() for c in core) or any(c in FORBIDDEN for c in core)
                or sum(c.isupper() for c in core) >= 2
                or re.fullmatch(r"[A-ZĐ]{1,3}\.", tok.rstrip(",;:"))
                or "." in core.strip(".")):
            out.append(core)
    return out


def punctuation_counts(text: str) -> tuple[int, int]:
    """(dấu phẩy, dấu kết câu) ngoài các token sẽ bị viết lại (dấu trong '$80,000' hay 'TP.HCM' không tính)."""
    rest = []
    for tok in nfc(text).split():
        core = tok.strip(".,;:!?…\"'“”‘’()")
        rest.append(tok.replace(core, " ", 1) if core and core in expandable_tokens(core) else tok)
    joined = " ".join(rest)
    return joined.count(","), len(re.findall(r"[.!?…]+", joined))


def needs_normalization(text: str) -> bool:
    return bool(expandable_tokens(text))


def validate_paragraphs(source: list[str], data: Any, min_keep: float = 0.95) -> list[str]:
    """Hard checks on VAI output. Any error triggers a correction round; if errors remain the whole
    batch is discarded and the original text is read."""
    if not isinstance(data, dict) or not isinstance(data.get("paragraphs"), list):
        return ['Thiếu khóa "paragraphs" (mảng chuỗi).']
    out = data["paragraphs"]
    if len(out) != len(source):
        return [f'"paragraphs" có {len(out)} phần tử, phải đúng {len(source)} (một phần tử cho mỗi đoạn đầu vào).']
    errors: list[str] = []
    for i, (src, dst) in enumerate(zip(source, out), 1):
        if not isinstance(dst, str) or not dst.strip():
            errors.append(f"Đoạn {i} rỗng hoặc không phải chuỗi.")
            continue
        dst = nfc(dst)
        digits = sorted({m for m in re.findall(r"\d+", dst)})
        if digits:
            errors.append(f"Đoạn {i} còn chữ số: {', '.join(digits[:8])}. Viết thành chữ.")
        symbols = sorted({c for c in dst if c in FORBIDDEN})
        if symbols:
            errors.append(f"Đoạn {i} còn ký hiệu: {' '.join(symbols)}. Viết thành chữ hoặc bỏ.")
        need = Counter(plain_words(src))
        have = Counter(w.lower() for w in all_words(dst))
        missing = need - have
        total = sum(need.values())
        if total and (total - sum(missing.values())) / total < min_keep:
            errors.append(f"Đoạn {i} bị mất hoặc đổi từ gốc: {', '.join(list(missing)[:10])}. "
                          "Giữ nguyên mọi từ, chỉ đổi số, ký hiệu, viết tắt.")
        wrong = wrong_numbers(src, dst)
        if wrong:
            errors.append(f"Đoạn {i} đọc sai hoặc thiếu số: {'; '.join(wrong[:6])}.")
        src_marks, dst_marks = punctuation_counts(src), punctuation_counts(dst)
        if dst_marks[0] < src_marks[0]:
            errors.append(f"{SOFT}Đoạn {i} bị mất dấu phẩy ({src_marks[0]} còn {dst_marks[0]}). Giữ mọi dấu phẩy của bản gốc.")
        if dst_marks[1] < src_marks[1]:
            errors.append(f"{SOFT}Đoạn {i} bị mất dấu kết câu ({src_marks[1]} còn {dst_marks[1]}). Giữ mọi dấu chấm, chấm hỏi, chấm than.")
        budget = sum(max(4, 3 * len(t)) for t in expandable_tokens(src)) + 3
        extra = len(all_words(dst)) - len(all_words(src))
        if extra > budget:
            errors.append(f"Đoạn {i} dài thêm {extra} từ, quá mức cần để viết số và ký hiệu thành chữ. "
                          "Không thêm nội dung.")
    return errors


def batches(paragraphs: list[str], max_chars: int) -> list[list[str]]:
    groups: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for p in paragraphs:
        if cur and size + len(p) > max_chars:
            groups.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += len(p)
    if cur:
        groups.append(cur)
    return groups


class TextNormalizer:
    def __init__(self, root: Path, router: Router | None = None, cache_size: int = 500) -> None:
        self.root = root
        self.router = router or Router(root, log_file=root / "logs" / "llm-usage.jsonl")
        self.template = (root / "prompts" / "vai" / "text-normalize.md").read_text(encoding="utf-8")
        self._cache: dict[str, str] = {}
        self._cache_size = cache_size
        self._lock = threading.Lock()

    def _prompt(self, paragraphs: list[str]) -> str:
        return (self.template.replace("{{PARAGRAPH_COUNT}}", str(len(paragraphs)))
                .replace("{{PARAGRAPHS_JSON}}", json.dumps(paragraphs, ensure_ascii=False, indent=1)))

    def _cache_key(self, model: str, batch: list[str]) -> str:
        raw = json.dumps([PROMPT_VERSION, model, batch], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def normalize(self, text: str, mode: str = "auto") -> dict:
        """mode: 'auto' follows config/llm-routing.json; 'off' skips VAI for this request.
        Returns {text, provider, reason, changed, batches, fallback_batches, corrections, usage, problems}."""
        original = text
        result: dict[str, Any] = {"text": original, "provider": "none", "changed": False, "batches": 0,
                                  "fallback_batches": 0, "corrections": 0,
                                  "usage": {"prompt_tokens": 0, "completion_tokens": 0}, "problems": []}
        if mode == "off":
            return {**result, "reason": "disabled for this request"}
        route = self.router.resolve(TASK)
        if route["provider"] != "vai":
            return {**result, "reason": route["reason"]}
        cfg = (route["routing"].get("providers") or {}).get("vai") or {}
        task_cfg = (route["routing"].get("taskOptions") or {}).get(TASK) or {}
        if task_cfg.get("skipWhenClean", False) and not needs_normalization(text):
            return {**result, "reason": "nothing to normalize"}

        client = route["client"]
        paragraphs = split_paragraphs(text)
        out_paragraphs: list[str] = []
        groups = batches(paragraphs, int(task_cfg.get("maxBatchChars", 2500)))
        result.update(provider="vai", reason="normalized by vai", batches=len(groups))
        for group in groups:
            key = self._cache_key(client.model, group)
            with self._lock:
                cached = self._cache.get(key)
            if cached is not None:
                out_paragraphs.extend(json.loads(cached))
                continue
            try:
                res = client.generate_structured_output(
                    TASK, self._prompt(group),
                    validate=lambda data, g=group: validate_paragraphs(g, data, task_cfg.get("minWordKeep", 0.95)),
                    system=SYSTEM,
                    temperature=task_cfg.get("temperature", cfg.get("temperature", 0.1)),
                    max_output_tokens=task_cfg.get("maxOutputTokens", cfg.get("maxOutputTokens")),
                )
            except LlmError as err:
                details = err.details if isinstance(err.details, dict) else {}
                problems = details.get("problems") or []
                last = details.get("last_data")
                if err.code == "invalid_output" and problems and all(p.startswith(SOFT) for p in problems) \
                        and isinstance(last, dict) and not [e for e in validate_paragraphs(group, last) if not e.startswith(SOFT)]:
                    # Only pause/punctuation issues remain: keep VAI's text, report the issues.
                    res = {"data": last, "corrections": details.get("corrections", 0), "usage": details.get("usage") or {}}
                    result["problems"].extend(problems[:3])
                    result.setdefault("soft_batches", 0)
                    result["soft_batches"] += 1
                    fixed = [nfc(p).strip() for p in last["paragraphs"]]
                    result["corrections"] += res["corrections"]
                    for k in ("prompt_tokens", "completion_tokens"):
                        result["usage"][k] += res["usage"].get(k, 0)
                    out_paragraphs.extend(fixed)
                    continue
                # Never read a normalization with hard errors: fall back to the original batch.
                result["fallback_batches"] += 1
                result["problems"].append(f"{err.code}: {err}" + (
                    f" ({'; '.join(details.get('problems', [])[:3])})" if details.get("problems") else ""))
                for k in ("prompt_tokens", "completion_tokens"):
                    result["usage"][k] += (details.get("usage") or {}).get(k, 0)
                out_paragraphs.extend(group)
                continue
            fixed = [nfc(p).strip() for p in res["data"]["paragraphs"]]
            result["corrections"] += res["corrections"]
            for k in ("prompt_tokens", "completion_tokens"):
                result["usage"][k] += res["usage"][k]
            with self._lock:
                if len(self._cache) >= self._cache_size:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[key] = json.dumps(fixed, ensure_ascii=False)
            out_paragraphs.extend(fixed)

        if result["fallback_batches"] == len(groups):
            result.update(provider="none", reason="fallback: vai output rejected or failed, reading original text")
            return result
        if result["fallback_batches"]:
            result["reason"] = f"normalized by vai, {result['fallback_batches']}/{len(groups)} batch(es) kept original"
        normalized = "\n\n".join(out_paragraphs)
        result.update(text=normalized, changed=normalized != "\n\n".join(paragraphs))
        return result

    def status(self) -> dict:
        routing = self.router.routing()
        enabled = bool(routing.get("enabled")) and (routing.get("tasks") or {}).get(TASK) == "vai"
        client = self.router.client(routing)
        return {"enabled": enabled, "configured": client.config_problem() is None,
                "config_problem": client.config_problem(), "model": client.model or None}
