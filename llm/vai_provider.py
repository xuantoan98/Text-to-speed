"""Viettel VAI-1.3 provider adapter (port of remotion-test scripts/lib/llm/vai-provider.mjs).

VAI-1.3 Model Hub is OpenAI-compatible: POST {base}/chat/completions, Bearer auth, model 'VAI-1.3'
(verified 2026-12-17 in remotion-test). The wire format is isolated in REQUEST_FORMATS so another
format can be added without touching retry, timeout, JSON or logging logic.

Interface:
    health_check()                                -> {ok, code?, reason?, latency_ms}
    generate_text(task, system, prompt, ...)      -> {text, truncated, usage, latency_ms, attempts}
    generate_structured_output(..., validate)     -> {data, text, usage, latency_ms, attempts, corrections}
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable


class LlmError(Exception):
    """code: config | auth | permission | bad_request | timeout | rate_limit | server | network
    | invalid_response | invalid_output"""

    def __init__(self, message: str, code: str, status: int | None = None,
                 transient: bool = False, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.transient = transient
        self.details = details
        self.attempts = 1


# ── Wire formats ──────────────────────────────────────────────────────────────
def _openai_build(model: str, messages: list[dict], temperature: float, max_output_tokens: int,
                  json_mode: bool) -> dict:
    body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                            "max_tokens": max_output_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


def _openai_parse(body: Any) -> dict:
    try:
        choice = body["choices"][0]
        text = choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        text = None
    if not isinstance(text, str):
        raise LlmError("Response has no choices[0].message.content", "invalid_response", details=body)
    u = body.get("usage") or {}
    return {
        "text": text,
        # 'length' = reply hit max_tokens and is cut off (VAI-1.3 spends output tokens on reasoning).
        "truncated": choice.get("finish_reason") == "length",
        "usage": {
            "prompt_tokens": u.get("prompt_tokens"),
            "completion_tokens": u.get("completion_tokens"),
            "total_tokens": u.get("total_tokens"),
        },
    }


REQUEST_FORMATS: dict[str, dict[str, Callable]] = {
    "openai-chat": {"build": _openai_build, "parse": _openai_parse},
}


# ── Helpers ───────────────────────────────────────────────────────────────────
def classify_status(status: int) -> tuple[str, bool]:
    if status == 401:
        return "auth", False
    if status == 403:
        return "permission", False
    if status == 408:
        return "timeout", True
    if status == 429:
        return "rate_limit", True
    if status >= 500:
        return "server", True
    return "bad_request", False


def extract_json(text: Any) -> Any:
    """Pull a JSON value out of model text: raw JSON, ```json fences, or the first {...}/[...] block."""
    if not isinstance(text, str):
        raise ValueError("output is not text")
    trimmed = text.strip()
    tries = [trimmed]
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", trimmed, re.I)
    if fence:
        tries.append(fence.group(1).strip())
    starts = [i for i in (trimmed.find("{"), trimmed.find("[")) if i >= 0]
    end = max(trimmed.rfind("}"), trimmed.rfind("]"))
    if starts and end > min(starts):
        tries.append(trimmed[min(starts):end + 1])
    last_err: Exception | None = None
    for t in tries:
        try:
            return json.loads(t)
        except Exception as err:  # noqa: BLE001
            last_err = err
    raise ValueError(f"not valid JSON ({last_err or 'empty'})")


_LOG_LOCK = threading.Lock()


def append_log(log_file: Path | None, entry: dict) -> None:
    if not log_file:
        return
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK, log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - logging must never break generation
        pass


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# ── Provider ──────────────────────────────────────────────────────────────────
class VaiProvider:
    name = "vai"

    def __init__(self, config: dict | None = None, env: dict | None = None,
                 log_file: Path | None = None, backoff_s: float = 0.8) -> None:
        import os

        config = config or {}
        env = os.environ if env is None else env
        self.config = config
        self.base_url = (env.get(config.get("baseUrlEnv", "VAI_BASE_URL")) or "").rstrip("/")
        self._api_key = env.get(config.get("apiKeyEnv", "VAI_API_KEY")) or ""
        self.model = env.get(config.get("modelEnv", "VAI_MODEL")) or ""
        self.format = REQUEST_FORMATS.get(config.get("requestFormat", "openai-chat"))
        self.timeout_s = (config.get("timeoutMs") or 60000) / 1000
        self.max_retries = min(config.get("maxRetries", 2), 2)
        self.max_json_corrections = min(config.get("maxJsonCorrections", 2), 2)
        self.log_file = log_file
        self.backoff_s = backoff_s

    def config_problem(self) -> str | None:
        if not self.format:
            return f"unknown requestFormat '{self.config.get('requestFormat')}'"
        missing = [name for name, val in (
            (self.config.get("baseUrlEnv", "VAI_BASE_URL"), self.base_url),
            (self.config.get("apiKeyEnv", "VAI_API_KEY"), self._api_key),
            (self.config.get("modelEnv", "VAI_MODEL"), self.model),
        ) if not val]
        return f"missing environment variable(s): {', '.join(missing)}" if missing else None

    def _headers(self) -> dict[str, str]:
        header = self.config.get("authHeader", "Authorization")
        scheme = self.config.get("authScheme", "Bearer")
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            header: f"{scheme} {self._api_key}" if scheme else self._api_key,
        }

    def _call_once(self, method: str, url_path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{url_path}", data=data, method=method,
                                     headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as res:
                raw = res.read().decode("utf-8", "replace")
                status = res.status
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace") if err.fp else ""
            code, transient = classify_status(err.code)
            retry_after = err.headers.get("retry-after") if err.headers else None
            try:
                retry_after_s = float(retry_after) if retry_after else None
            except ValueError:
                retry_after_s = None
            raise LlmError(f"HTTP {err.code}: {raw[:300]}", code, status=err.code, transient=transient,
                           details={"retry_after_s": retry_after_s}) from None
        except TimeoutError:
            raise LlmError(f"Timed out after {self.timeout_s:g} s", "timeout", transient=True) from None
        except urllib.error.URLError as err:
            if isinstance(err.reason, TimeoutError):
                raise LlmError(f"Timed out after {self.timeout_s:g} s", "timeout", transient=True) from None
            raise LlmError(f"Network error: {err.reason}", "network", transient=True) from None
        except OSError as err:
            raise LlmError(f"Network error: {err}", "network", transient=True) from None
        try:
            return json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            raise LlmError("Response body is not JSON", "invalid_response", status=status,
                           details=raw[:300]) from None

    def _with_retry(self, fn: Callable[[], Any]) -> tuple[Any, int]:
        """Retry transient failures up to max_retries; never retry auth/permission/bad_request."""
        attempt = 0
        while True:
            attempt += 1
            try:
                return fn(), attempt
            except LlmError as err:
                err.attempts = attempt
                if not err.transient or attempt > self.max_retries:
                    raise
                hinted = (err.details or {}).get("retry_after_s") if isinstance(err.details, dict) else None
                time.sleep(min(max(hinted or 0, self.backoff_s * 2 ** (attempt - 1)), 10))

    def chat(self, task: str, messages: list[dict], temperature: float | None = None,
             max_output_tokens: int | None = None, json_mode: bool = False) -> dict:
        problem = self.config_problem()
        if problem:
            raise LlmError(f"VAI not configured: {problem}", "config")
        started = time.monotonic()
        body = self.format["build"](
            self.model, messages,
            temperature if temperature is not None else self.config.get("temperature", 0.6),
            max_output_tokens or self.config.get("maxOutputTokens", 4096),
            json_mode,
        )
        prompt_chars = sum(len(str(m.get("content", ""))) for m in messages)
        chat_path = self.config.get("chatPath", "/chat/completions")
        try:
            value, attempts = self._with_retry(
                lambda: self.format["parse"](self._call_once("POST", chat_path, body)))
        except LlmError as err:
            append_log(self.log_file, {"ts": _now_iso(), "provider": "vai", "model": self.model, "task": task,
                                       "status": "error", "code": err.code, "http_status": err.status,
                                       "attempts": err.attempts,
                                       "latency_ms": int((time.monotonic() - started) * 1000),
                                       "prompt_chars": prompt_chars})
            raise
        latency_ms = int((time.monotonic() - started) * 1000)
        append_log(self.log_file, {"ts": _now_iso(), "provider": "vai", "model": self.model, "task": task,
                                   "status": "truncated" if value["truncated"] else "ok", "attempts": attempts,
                                   "latency_ms": latency_ms, "prompt_chars": prompt_chars, **value["usage"]})
        return {**value, "latency_ms": latency_ms, "attempts": attempts}

    def health_check(self) -> dict:
        started = time.monotonic()
        problem = self.config_problem()
        if problem:
            return {"ok": False, "code": "config", "reason": problem, "latency_ms": 0}
        try:
            self._call_once("GET", self.config.get("healthPath", "/models"))
            return {"ok": True, "latency_ms": int((time.monotonic() - started) * 1000)}
        except LlmError as err:
            return {"ok": False, "code": err.code, "reason": str(err),
                    "latency_ms": int((time.monotonic() - started) * 1000)}

    def generate_text(self, task: str, prompt: str, system: str | None = None, **kw: Any) -> dict:
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}]
        return self.chat(task, messages, **kw)

    def generate_structured_output(self, task: str, prompt: str, validate: Callable[[Any], list[str]],
                                   system: str | None = None, temperature: float | None = None,
                                   max_output_tokens: int | None = None) -> dict:
        """Ask for JSON, parse it, run validate(data) -> [errors], and send errors back for at most
        max_json_corrections correction rounds. Stops early when the model repeats the same errors."""
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}]
        attempts = latency_ms = 0
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        problems: list[str] = []
        last_data: Any = None
        prev_key: str | None = None
        for rnd in range(self.max_json_corrections + 1):
            res = self.chat(task, messages, temperature=temperature, max_output_tokens=max_output_tokens,
                            json_mode=True)
            attempts += res["attempts"]
            latency_ms += res["latency_ms"]
            usage["prompt_tokens"] += res["usage"]["prompt_tokens"] or 0
            usage["completion_tokens"] += res["usage"]["completion_tokens"] or 0
            data = None
            try:
                data = extract_json(res["text"])
                last_data = data
                problems = list(validate(data) or [])
                if res["truncated"]:
                    problems.insert(0, "Câu trả lời bị cắt (hết max tokens). Trả lại JSON ngắn gọn và đầy đủ.")
            except ValueError as err:
                problems = [f"Kết quả {err}. Chỉ trả về một object JSON, không văn xuôi, không code fence."]
            stats = {"attempts": attempts, "usage": usage, "latency_ms": latency_ms, "corrections": rnd}
            if not problems:
                return {"data": data, "text": res["text"], **stats}
            key = json.dumps(problems, ensure_ascii=False)
            if rnd > 0 and key == prev_key:
                append_log(self.log_file, {"ts": _now_iso(), "provider": "vai", "model": self.model, "task": task,
                                           "status": "invalid_output", "round": rnd, "problems": problems[:20],
                                           "stopped": "no progress"})
                raise LlmError(f"Structured output unchanged after correction round {rnd}; stopped early",
                               "invalid_output", details={"problems": problems, "last_data": last_data, **stats})
            prev_key = key
            append_log(self.log_file, {"ts": _now_iso(), "provider": "vai", "model": self.model, "task": task,
                                       "status": "invalid_output", "round": rnd, "problems": problems[:20]})
            messages.append({"role": "assistant", "content": res["text"]})
            messages.append({"role": "user", "content": (
                "Kết quả chưa hợp lệ. Sửa đúng các lỗi sau và trả lại TOÀN BỘ JSON (chỉ JSON):\n- "
                + "\n- ".join(problems[:20]))})
        raise LlmError(f"Structured output still invalid after {self.max_json_corrections} correction(s)",
                       "invalid_output", details={"problems": problems, "last_data": last_data,
                                                  "attempts": attempts, "usage": usage,
                                                  "latency_ms": latency_ms,
                                                  "corrections": self.max_json_corrections})
