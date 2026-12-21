#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import default as email_policy
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
OUTPUT_DIR = APP_DIR / "outputs"
UPLOAD_DIR = APP_DIR / "uploads"
DEFAULT_MODEL_ID = "pnnbao-ump/VieNeu-TTS-v2"
DEFAULT_API_BASE = "http://localhost:23333/v1"
# v3 Turbo trên CPU (ONNX): "int8" nhanh hơn fp32 và nhỏ hơn 4 lần, cần CPU có AVX-VNNI/AVX-512 VNNI
# (máy không có VNNI thì int8 có thể méo tiếng). Đổi bằng biến môi trường VIENEU_PRECISION=fp32
# hoặc "precision" trong từng request.
DEFAULT_PRECISION = os.environ.get("VIENEU_PRECISION", "int8").strip().lower()
PRECISIONS = {"fp32", "int8"}

sys.path.insert(0, str(APP_DIR))
from llm.normalize import TextNormalizer  # noqa: E402
from llm.router import load_dotenv  # noqa: E402

load_dotenv(APP_DIR)
NORMALIZER = TextNormalizer(APP_DIR)


@dataclass(frozen=True)
class EngineConfig:
    mode: str
    emotion: str
    api_base: str
    model_name: str
    precision: str = "fp32"


class VieneuRuntime:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[EngineConfig, Any] = {}

    def get(self, config: EngineConfig) -> Any:
        with self._lock:
            if config not in self._cache:
                self._cache[config] = self._create(config)
            return self._cache[config]

    def _create(self, config: EngineConfig) -> Any:
        try:
            from vieneu import Vieneu
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Chưa cài SDK `vieneu`. Chạy: pip install -r vieneu_tts_app/requirements.txt"
            ) from exc

        kwargs: dict[str, Any] = {"emotion": config.emotion}
        if config.mode == "remote":
            kwargs.update(
                {
                    "mode": "remote",
                    "api_base": config.api_base,
                    "model_name": config.model_name,
                }
            )
        elif config.mode == "turbo":
            kwargs["mode"] = "turbo"
        elif config.mode == "standard":
            # "standard" = VieNeu-TTS v3 Turbo (ghi rõ thay vì dựa vào mặc định của SDK).
            # "turbo" ở trên là bản turbo cũ v1/v2 (GGUF), không phải v3 Turbo.
            kwargs.update({"mode": "v3turbo", "precision": config.precision})
        else:
            raise ValueError(f"Mode không hợp lệ: {config.mode}")

        return Vieneu(**kwargs)


RUNTIME = VieneuRuntime()


def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def safe_file_name(prefix: str, ext: str = ".wav") -> str:
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{timestamp}-{uuid.uuid4().hex[:8]}{ext}"


def normalize_config(payload: dict[str, Any]) -> EngineConfig:
    mode = str(payload.get("mode") or "standard").strip().lower()
    emotion = str(payload.get("emotion") or "natural").strip().lower()
    api_base = str(payload.get("api_base") or DEFAULT_API_BASE).strip()
    model_name = str(payload.get("model_name") or DEFAULT_MODEL_ID).strip()
    precision = str(payload.get("precision") or DEFAULT_PRECISION).strip().lower()
    if precision not in PRECISIONS:
        precision = "fp32"

    if mode not in {"standard", "turbo", "remote"}:
        mode = "standard"
    if emotion not in {"natural", "storytelling"}:
        emotion = "natural"

    return EngineConfig(
        mode=mode,
        emotion=emotion,
        api_base=api_base,
        model_name=model_name,
        precision=precision if mode == "standard" else "fp32",
    )


def list_voices(config: EngineConfig) -> list[dict[str, str]]:
    tts = RUNTIME.get(config)
    voices = tts.list_preset_voices()
    return [{"description": str(desc), "id": str(voice_id)} for desc, voice_id in voices]


def synthesize(payload: dict[str, Any], files: dict[str, Path]) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ValueError("Vui lòng nhập văn bản cần đọc.")

    config = normalize_config(payload)
    tts = RUNTIME.get(config)

    # VAI-1.3 text normalization: falls back to the original text when off, failing or rejected.
    norm = NORMALIZER.normalize(text, mode=normalize_mode(payload))
    spoken_text = norm["text"]

    infer_kwargs: dict[str, Any] = {"text": spoken_text}
    voice_id = str(payload.get("voice_id") or "").strip()
    ref_audio = files.get("ref_audio")
    ref_text = str(payload.get("ref_text") or "").strip()

    if ref_audio:
        infer_kwargs["ref_audio"] = str(ref_audio)
        if ref_text:
            infer_kwargs["ref_text"] = ref_text
    elif voice_id:
        infer_kwargs["voice"] = tts.get_preset_voice(voice_id)

    emotion_tag = str(payload.get("emotion_tag") or "").strip()
    if emotion_tag == "natural_tag":
        infer_kwargs["emotion_tag"] = "<|emotion_0|>"
    elif emotion_tag == "storytelling_tag":
        infer_kwargs["emotion_tag"] = None

    repetition_penalty = str(payload.get("repetition_penalty") or "").strip()
    if repetition_penalty:
        infer_kwargs["repetition_penalty"] = float(repetition_penalty)

    audio = tts.infer(**infer_kwargs)

    out_name = safe_file_name(config.mode)
    out_path = OUTPUT_DIR / out_name
    tts.save(audio, str(out_path))

    return {
        "audio_url": f"/outputs/{out_name}",
        "file_name": out_name,
        "mode": config.mode,
        "emotion": config.emotion,
        "used_clone": bool(ref_audio),
        "used_voice": voice_id if voice_id and not ref_audio else "",
        "precision": config.precision,
        "spoken_text": spoken_text,
        "text_normalization": {k: v for k, v in norm.items() if k != "text"},
    }


def normalize_mode(payload: dict[str, Any]) -> str:
    """'auto' (default) follows config/llm-routing.json; 'off' skips VAI for this request."""
    value = str(payload.get("normalize") or "auto").strip().lower()
    return "off" if value in {"off", "false", "0", "no"} else "auto"


def normalize_only(payload: dict[str, Any]) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ValueError("Vui lòng nhập văn bản cần chuẩn hóa.")
    return NORMALIZER.normalize(text, mode=normalize_mode(payload))


def parse_multipart(handler: SimpleHTTPRequestHandler) -> tuple[dict[str, Any], dict[str, Path]]:
    length = int(handler.headers.get("Content-Length", "0"))
    content_type = handler.headers.get("Content-Type", "")
    raw_body = handler.rfile.read(length)
    raw_message = (
        f"Content-Type: {content_type}\r\nContent-Length: {length}\r\n\r\n".encode("utf-8")
        + raw_body
    )
    message = BytesParser(policy=email_policy).parsebytes(raw_message)
    payload: dict[str, Any] = {}
    files: dict[str, Path] = {}

    for part in message.iter_parts():
        key = part.get_param("name", header="content-disposition")
        if not key:
            continue

        filename = part.get_filename()
        data = part.get_payload(decode=True) or b""

        if filename:
            suffix = Path(filename).suffix.lower() or ".wav"
            upload_path = UPLOAD_DIR / safe_file_name("ref", suffix)
            with upload_path.open("wb") as file:
                file.write(data)
            files[key] = upload_path
        else:
            charset = part.get_content_charset() or "utf-8"
            payload[key] = data.decode(charset, "replace")

    return payload, files


def parse_json_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class AppHandler(SimpleHTTPRequestHandler):
    server_version = "VieNeuTTSApp/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.serve_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
            return
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "precision": DEFAULT_PRECISION if DEFAULT_PRECISION in PRECISIONS else "fp32"})
            return
        if parsed.path == "/api/llm/status":
            self.send_json({"ok": True, "text_normalization": NORMALIZER.status()})
            return
        if parsed.path == "/api/voices":
            self.handle_voices(parsed.query)
            return
        if parsed.path.startswith("/assets/"):
            self.serve_static(parsed.path.removeprefix("/assets/"))
            return
        if parsed.path.startswith("/outputs/"):
            self.serve_output(parsed.path.removeprefix("/outputs/"))
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path not in {"/api/synthesize", "/api/normalize"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        try:
            content_type = self.headers.get("Content-Type", "")
            if content_type.startswith("multipart/form-data"):
                payload, files = parse_multipart(self)
            else:
                payload = parse_json_body(self)
                files = {}
            if parsed.path == "/api/normalize":
                result = normalize_only(payload)
            else:
                result = synthesize(payload, files)
            self.send_json({"ok": True, "result": result})
        except Exception as exc:
            body: dict[str, Any] = {"ok": False, "error": str(exc)}
            if os.environ.get("VIENEU_APP_DEBUG") == "1":
                body["trace"] = traceback.format_exc(limit=2)
            self.send_json(
                body,
                status=HTTPStatus.BAD_REQUEST,
            )

    def handle_voices(self, query: str) -> None:
        try:
            params = {key: values[0] for key, values in parse_qs(query).items()}
            voices = list_voices(normalize_config(params))
            self.send_json({"ok": True, "voices": voices})
        except Exception as exc:
            self.send_json(
                {"ok": False, "error": str(exc), "voices": []},
                status=HTTPStatus.BAD_REQUEST,
            )

    def serve_static(self, name: str) -> None:
        path = (STATIC_DIR / name).resolve()
        if not path.is_relative_to(STATIC_DIR):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        content_type = "text/plain"
        if path.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif path.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        self.serve_file(path, content_type)

    def serve_output(self, name: str) -> None:
        path = (OUTPUT_DIR / name).resolve()
        if not path.is_relative_to(OUTPUT_DIR):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        self.serve_file(path, "audio/wav")

    def serve_file(self, path: Path, content_type: str) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, body: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), format % args))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the VieNeu TTS web app.")
    parser.add_argument("--host", default=os.environ.get("VIENEU_APP_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("VIENEU_APP_PORT", "8787")),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ensure_dirs()
    server = ThreadingHTTPServer((args.host, args.port), AppHandler)
    print(f"VieNeu TTS app running at http://{args.host}:{args.port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
