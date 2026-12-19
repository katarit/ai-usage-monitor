"""Shared account quota via Codex app-server. This client never starts a turn."""
from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from .models import RateLimitWindow, utc_now
from .parser import parse_timestamp, parse_unix_timestamp
from .providers import CODEX_ONLINE_USAGE_SOURCE, RateLimitSnapshot

DEFAULT_TTL_SECONDS = 60
AUTH_REFRESH_SECONDS = 6 * 3600
CACHE_NAME = "codex-online-usage-cache.json"
HISTORY_KEEP = 240


class AccountReadError(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def codex_command() -> list[str]:
    executable = shutil.which("codex")
    if executable is None:
        raise AccountReadError("Codex CLI unavailable")
    if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
        # Preserve argument boundaries without executing the npm shell shim.
        entry = Path(executable).parent / "node_modules/@openai/codex/bin/codex.js"
        node = shutil.which("node")
        if not entry.is_file() or node is None:
            raise AccountReadError("Codex CLI executable unavailable")
        return [node, str(entry)]
    return [executable]


class AccountClient:
    def __init__(self, home: Path, *, command: list[str] | None = None, timeout: float = 30):
        self.home, self.command, self.timeout = home, command, timeout
        self.messages: queue.Queue = queue.Queue()
        self.request_id = 0

    def __enter__(self):
        env = dict(os.environ)
        env.setdefault("CODEX_HOME", str(self.home / ".codex"))
        self.process = subprocess.Popen(
            [*(self.command or codex_command()), "app-server"], cwd=self.home, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.call("initialize", {"clientInfo": {"name": "ai_usage_monitor", "version": "1.2.0"}})
            self.send({"method": "initialized"})
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    value = json.loads(line)
                except ValueError:
                    continue
                if isinstance(value, dict):
                    self.messages.put(value)
        finally:
            self.messages.put(None)

    def send(self, message: dict):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def call(self, method: str, params: dict | None = None) -> dict:
        if method not in {"initialize", "account/read", "account/rateLimits/read"}:
            raise ValueError("unsupported account-read method")
        self.request_id += 1
        request = {"id": self.request_id, "method": method}
        if params is not None:
            request["params"] = params
        self.send(request)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                value = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise AccountReadError("request timed out") from None
            if value is None:
                raise AccountReadError("Codex app-server exited")
            if value.get("id") != self.request_id:
                continue
            if value.get("error"):
                error = value["error"]
                text = str(error.get("message", "")).lower() if isinstance(error, dict) else ""
                # Raw errors may contain account data; expose only a fixed category.
                if re.search(r"\b(?:401|403)\b", text) or "unauthorized" in text:
                    raise AccountReadError("authentication failed")
                if re.search(r"\b429\b", text) or any(word in text for word in ("rate limited", "rate limit exceeded", "too many requests", "overloaded")):
                    raise AccountReadError("rate limited")
                if any(word in text for word in ("token", "auth", "login")):
                    raise AccountReadError("authentication failed")
                raise AccountReadError("account request failed")
            result = value.get("result")
            if not isinstance(result, dict):
                raise AccountReadError("invalid account response")
            return result

    def __exit__(self, *_):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                # The npm entry point has a native child; terminate our whole tree.
                try:
                    subprocess.run(["taskkill.exe", "/PID", str(self.process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=5, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
        self.reader.join(timeout=3)
        self.process.stdout.close()


def fetch_account_usage(home: Path, *, refresh_auth: bool = False) -> tuple[dict, bool]:
    with AccountClient(home) as client:
        try:
            account = client.call("account/read", {"refreshToken": refresh_auth}).get("account")
        except AccountReadError as exc:
            if exc.kind != "authentication failed" or refresh_auth:
                raise
            refresh_auth = True
            account = client.call("account/read", {"refreshToken": True}).get("account")
        if not isinstance(account, dict) or account.get("type") != "chatgpt":
            raise AccountReadError("ChatGPT login required")
        try:
            response = client.call("account/rateLimits/read")
        except AccountReadError as exc:
            if exc.kind != "authentication failed" or refresh_auth:
                raise
            client.call("account/read", {"refreshToken": True})
            refresh_auth = True
            response = client.call("account/rateLimits/read")
    return sanitize_response(response), refresh_auth


def sanitize_response(response: dict) -> dict:
    buckets = response.get("rateLimitsByLimitId")
    bucket = buckets.get("codex") if isinstance(buckets, dict) else None
    if not isinstance(bucket, dict):
        bucket = response.get("rateLimits")
    if not isinstance(bucket, dict) or bucket.get("limitId") not in (None, "codex"):
        raise AccountReadError("shared quota bucket unavailable")
    result = {"plan_type": bucket.get("planType") if isinstance(bucket.get("planType"), str) else None}
    for slot in ("primary", "secondary"):
        window = bucket.get(slot)
        if not isinstance(window, dict):
            continue
        percent, minutes, reset = (window.get(k) for k in ("usedPercent", "windowDurationMins", "resetsAt"))
        if (isinstance(percent, bool) or not isinstance(percent, (int, float))
                or not math.isfinite(percent) or not 0 <= percent <= 100
                or isinstance(minutes, bool) or not isinstance(minutes, int) or minutes not in (300, 10080)
                or isinstance(reset, bool) or not isinstance(reset, int) or parse_unix_timestamp(reset) is None):
            raise AccountReadError("invalid shared quota window")
        result[slot] = {"used_percent": percent, "window_minutes": minutes, "resets_at": reset}
    if not any(slot in result for slot in ("primary", "secondary")):
        raise AccountReadError("shared quota windows unavailable")
    credits = bucket.get("credits")
    if isinstance(credits, dict):
        balance = credits.get("balance")
        result["credit_balance"] = "unlimited" if credits.get("unlimited") is True else balance if isinstance(balance, str) else None
    return result


@dataclass
class CodexOnlineUsage:
    snapshots: list[RateLimitSnapshot]
    notes: list[str]
    error: str | None = None
    credit_balance: str | None = None


def snapshot(entry: dict) -> RateLimitSnapshot | None:
    response = entry.get("response")
    timestamp = cache_time(entry.get("fetched_at"))
    if not isinstance(response, dict) or timestamp is None:
        return None
    windows = []
    for slot in ("primary", "secondary"):
        w = response.get(slot)
        if isinstance(w, dict):
            minutes, percent, reset = (w.get(k) for k in ("window_minutes", "used_percent", "resets_at"))
            if (minutes in (300, 10080) and isinstance(percent, (int, float)) and not isinstance(percent, bool)
                    and math.isfinite(percent) and 0 <= percent <= 100
                    and isinstance(reset, int) and not isinstance(reset, bool)
                    and parse_unix_timestamp(reset) is not None):
                windows.append(RateLimitWindow("week" if minutes == 10080 else "5h", percent, minutes, parse_unix_timestamp(reset)))
    return RateLimitSnapshot(CODEX_ONLINE_USAGE_SOURCE, timestamp, windows, response.get("plan_type")) if windows else None


def read_cache(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def cache_time(value):
    return parse_timestamp(value) if isinstance(value, str) else None


def write_cache(path: Path, value: dict):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, allow_nan=False)
        temporary.replace(path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_codex_online_usage(home: Path, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> CodexOnlineUsage:
    path = home / ".ai-usage-monitor" / CACHE_NAME
    cache = read_cache(path)
    now = utc_now()
    entries = cache.get("history")
    history = [entry for entry in entries if isinstance(entry, dict) and snapshot(entry)] if isinstance(entries, list) else []

    def result(error=None):
        snapshots = [s for entry in history if (s := snapshot(entry)) is not None]
        balance = (history[-1].get("response") or {}).get("credit_balance") if history else None
        return CodexOnlineUsage(snapshots, [f"ChatGPT shared quota: {error}"] if error else [], error, balance)

    retry_at = cache_time(cache.get("retry_at"))
    if retry_at is not None and retry_at > now:
        return result(cache.get("error", "retry pending"))
    fetched = cache_time(history[-1].get("fetched_at")) if history else None
    if fetched is not None and 0 <= (now - fetched).total_seconds() < max(1, ttl_seconds):
        return result()
    refreshed = cache_time(cache.get("auth_refreshed_at"))
    refresh_auth = refreshed is None or (now - refreshed).total_seconds() >= AUTH_REFRESH_SECONDS
    try:
        response, did_refresh = fetch_account_usage(home, refresh_auth=refresh_auth)
    except (AccountReadError, OSError, ValueError) as exc:
        error = exc.kind if isinstance(exc, AccountReadError) else "local account client failed"
        previous = cache.get("failures", 0)
        failures = min(previous + 1, 6) if isinstance(previous, int) and 0 <= previous <= 6 else 1
        delay = min(3600, (300 if error == "rate limited" else 60) * 2 ** (failures - 1))
        cache.update(error=error, failures=failures, retry_at=(now + timedelta(seconds=delay)).isoformat())
        write_cache(path, cache)
        return result(error)
    history.append({"fetched_at": utc_now().isoformat(), "response": response})
    history = history[-HISTORY_KEEP:]
    cache = {"history": history, "auth_refreshed_at": utc_now().isoformat() if did_refresh else cache.get("auth_refreshed_at")}
    write_cache(path, cache)
    return result()
