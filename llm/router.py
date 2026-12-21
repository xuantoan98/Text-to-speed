"""Task routing for VAI-1.3 (config/llm-routing.json), port of remotion-test scripts/lib/llm/router.mjs.

'none' means the task is skipped and the TTS reads the original text, exactly as before this
integration. Fallback to 'none' happens when routing is disabled, the task is routed elsewhere,
VAI is not configured, or its health check fails.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from .vai_provider import VaiProvider

KNOWN_TASKS = ["textNormalize"]
DISABLED: dict[str, Any] = {"enabled": False, "tasks": {}, "providers": {}}


def load_routing(root: Path, file: str = "config/llm-routing.json") -> dict:
    try:
        return json.loads((root / file).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing or broken config means "off"
        return dict(DISABLED)


def load_dotenv(root: Path) -> None:
    """Load .env into os.environ once, without overriding variables already set."""
    path = root / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#"):
            continue
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if not m:
            continue
        value = re.sub(r"^(['\"])(.*)\1$", r"\2", m.group(2))
        os.environ.setdefault(m.group(1), value)


def configured_provider(routing: dict, task: str) -> str:
    if task not in KNOWN_TASKS:
        raise ValueError(f"Unknown task '{task}' (known: {', '.join(KNOWN_TASKS)})")
    if not routing.get("enabled"):
        return "none"
    return "vai" if (routing.get("tasks") or {}).get(task) == "vai" else "none"


class Router:
    """Resolves a task to a provider. The health check result is cached for healthCacheSec so a long
    episode split into many TTS calls does not ping VAI before every chunk."""

    def __init__(self, root: Path, env: dict | None = None, log_file: Path | None = None,
                 backoff_s: float = 0.8) -> None:
        self.root = root
        self.env = env
        self.log_file = log_file
        self.backoff_s = backoff_s
        self._lock = threading.Lock()
        self._health: tuple[float, dict] | None = None

    def routing(self) -> dict:
        return load_routing(self.root)  # re-read each time: toggling needs no restart

    def client(self, routing: dict | None = None) -> VaiProvider:
        routing = routing or self.routing()
        return VaiProvider(config=(routing.get("providers") or {}).get("vai") or {}, env=self.env,
                           log_file=self.log_file, backoff_s=self.backoff_s)

    def health(self, client: VaiProvider, ttl: float) -> dict:
        with self._lock:
            if self._health and time.monotonic() - self._health[0] < ttl:
                return self._health[1]
        result = client.health_check()
        with self._lock:
            self._health = (time.monotonic(), result)
        return result

    def resolve(self, task: str) -> dict:
        routing = self.routing()
        if configured_provider(routing, task) == "none":
            reason = "llm-routing disabled" if not routing.get("enabled") else f"task routed to {(routing.get('tasks') or {}).get(task, 'none')}"
            return {"provider": "none", "reason": reason, "routing": routing}
        client = self.client(routing)
        vai_cfg = (routing.get("providers") or {}).get("vai") or {}
        health = self.health(client, float(vai_cfg.get("healthCacheSec", 60)))
        if not health["ok"]:
            return {"provider": "none", "routing": routing, "health": health,
                    "reason": f"fallback: VAI unavailable ({health.get('code')}: {health.get('reason')})"}
        return {"provider": "vai", "reason": "routed to vai, health ok", "client": client,
                "health": health, "routing": routing}
