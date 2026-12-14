"""A local mock of the OpenRouter API for `make test` (PRD-03 AC-7): no network, no spend.

Serves /models, /models/<slug>/endpoints, /key, /generation and a streaming
/chat/completions on 127.0.0.1. Catalog data comes from the committed snapshot
config/snapshots/2026-11-25.json unless a test overrides it. Each model slug can be
given a behavior:

  kind: ok | mismatch | fail-then-ok | status | slow | stall-then-ok | keepalive | no-cost | byok

`byok` (PRD-16 edit E14) bills the call to the provider on the user's own key: `usage.cost` is
OpenRouter's fee only (`fee`, default 0), the real cost is in `cost_details.upstream_inference_cost`,
and /key counts it in `byok_usage`, not `usage`.

A `content_fn(body) -> str` in a behavior scripts the answer per request (PRD-06 tests).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[1]
# Paper C (PRD-01 edit E4): Paper A's committed catalog snapshot isn't copied. Without one the
# mock serves a one-model catalog; PRD-03 can commit its own snapshot here.
SNAPSHOT = REPO / "config" / "snapshots" / "openrouter-catalog.json"
MINI_CATALOG = {
    "models": {"test/model-a": {"id": "test/model-a", "name": "Test model A",
                                "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                                "context_length": 128000}},
    "endpoints": {"test/model-a": {"data": {"id": "test/model-a", "endpoints": [
        {"provider_name": "TestProvider", "tag": "testprovider",
         "pricing": {"prompt": "0.000001", "completion": "0.000002"}}]}}},
}

GOOD_ANSWER = """Here is the implementation.

impl.c
```c
#include <string.h>
int crypto_aead_encrypt(void) { return 0; }
```

selftest.c
```c
int main(void) { return 0; }
```
"""


def load_catalog() -> tuple[dict, dict]:
    snap = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else MINI_CATALOG
    models = {"data": [m for m in snap["models"].values() if m]}
    return models, dict(snap["endpoints"])


class MockOpenRouter:
    def __init__(self, behaviors: dict | None = None, models: dict | None = None, endpoints: dict | None = None):
        dm, de = load_catalog()
        self.models = models or dm
        self.endpoints = endpoints or de
        self.behaviors = behaviors or {}
        self.lock = threading.Lock()
        self.chat_calls: list[dict] = []
        self.generations: dict[str, dict] = {}
        self.attempts: dict[str, int] = {}
        self.key_usage = 10.0
        self.key_limit: float | None = 175.0     # Paper C tests set 30.0 (PRD-01 edit E4)
        self.key_limit_remaining: float | None = None
        self.key_calls = 0
        self.byok_usage = 0.0
        self.generation_lookups = 0
        self.generation_misses = 0           # 404s per id before the record shows up (lag)
        self._gen_seen: dict[str, int] = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def pinned_provider(self, slug: str, tag: str) -> str:
        for e in self.endpoints[slug]["data"]["endpoints"]:
            if e["tag"] == tag:
                return e["provider_name"]
        return "Unknown"

    def _handler(self):
        mock = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _json(self, code: int, obj, headers: dict | None = None):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                u = urlparse(self.path)
                p = u.path.removeprefix("/api/v1")
                if p == "/models":
                    return self._json(200, mock.models)
                if p.startswith("/models/") and p.endswith("/endpoints"):
                    slug = p[len("/models/"):-len("/endpoints")]
                    if slug in mock.endpoints:
                        return self._json(200, mock.endpoints[slug])
                    return self._json(404, {"error": {"code": 404, "message": "no such model"}})
                if p == "/key":
                    if "Authorization" not in self.headers:
                        return self._json(401, {"error": {"code": 401}})
                    mock.key_calls += 1
                    data = {"usage": mock.key_usage, "limit": mock.key_limit,
                            "byok_usage": mock.byok_usage, "include_byok_in_limit": False}
                    if mock.key_limit_remaining is not None:
                        data["limit_remaining"] = mock.key_limit_remaining
                    return self._json(200, {"data": data})
                if p == "/generation":
                    gid = parse_qs(u.query).get("id", [""])[0]
                    with mock.lock:
                        mock.generation_lookups += 1
                        seen = mock._gen_seen[gid] = mock._gen_seen.get(gid, 0) + 1
                    g = mock.generations.get(gid) if seen > mock.generation_misses else None
                    return self._json(200 if g else 404, {"data": g} if g else {"error": {"code": 404}})
                return self._json(404, {})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n))
                if not self.path.endswith("/chat/completions"):
                    return self._json(404, {})
                assert "Authorization" in self.headers
                slug = body["model"]
                b = dict(mock.behaviors.get(slug, {}))
                with mock.lock:
                    mock.chat_calls.append(body)
                    k = slug
                    mock.attempts[k] = mock.attempts.get(k, 0) + 1
                    attempt = mock.attempts[k]
                kind = b.get("kind", "ok")
                if kind == "status" or (kind == "fail-then-ok" and attempt <= b.get("fails", 1)):
                    hdr = {"Retry-After": str(b["retry_after"])} if "retry_after" in b else None
                    return self._json(b.get("status", 429), {"error": {"code": b.get("status", 429)}}, hdr)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self._stream(body, b, kind, attempt)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

            def _send(self, s: str):
                self.wfile.write(s.encode())
                self.wfile.flush()

            def _stream(self, body, b, kind, attempt):
                slug = body["model"]
                tag = body["provider"]["order"][0]
                provider = b.get("provider") or mock.pinned_provider(slug, tag)
                if kind == "mismatch":
                    provider = "SomeOtherProvider"
                gid = f"gen-{uuid.uuid4().hex[:12]}"
                content = b["content_fn"](body) if "content_fn" in b else b.get("content", GOOD_ANSWER)
                finish = b.get("finish_reason", "stop")
                self._send(": OPENROUTER PROCESSING\n\n")
                if kind == "stall-then-ok" and attempt == 1:
                    time.sleep(b.get("stall", 3.0))
                    return
                if kind == "keepalive":
                    end = time.time() + b.get("seconds", 2.0)
                    while time.time() < end:
                        time.sleep(0.25)
                        self._send(": OPENROUTER PROCESSING\n\n")
                pieces = [content[i:i + 40] for i in range(0, len(content), 40)] or [""]
                for i, piece in enumerate(pieces):
                    chunk = {"id": gid, "model": slug + "-20261101", "provider": provider, "object":
                             "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": piece}}]}
                    self._send("data: " + json.dumps(chunk) + "\n\n")
                    if kind == "slow":
                        time.sleep(b.get("delay", 0.2))
                prompt_tokens = sum(len((m.get("content") or "").encode()) for m in body["messages"]) // 4
                completion_tokens = max(1, len(content) // 4)
                cost = round((prompt_tokens * 2 + completion_tokens * 10) / 1e6, 8)
                usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                         "total_tokens": prompt_tokens + completion_tokens,
                         "completion_tokens_details": {"reasoning_tokens": b.get("reasoning_tokens", 0)}}
                if kind == "byok":
                    fee = b.get("fee", 0.0)
                    usage.update({"cost": fee, "is_byok": True,
                                  "cost_details": {"upstream_inference_cost": cost}})
                elif kind != "no-cost":
                    usage["cost"] = cost
                final = {"id": gid, "model": slug + "-20261101", "provider": provider,
                         "choices": [{"index": 0, "delta": {}, "finish_reason": finish,
                                      "native_finish_reason": finish}], "usage": usage}
                with mock.lock:
                    mock.generations[gid] = {"id": gid, "total_cost": b.get("fee", 0.0) if kind == "byok" else cost,
                                             "provider_name": provider, "is_byok": kind == "byok",
                                             "upstream_inference_cost": cost if kind == "byok" else None,
                                             "native_tokens_prompt": prompt_tokens,
                                             "native_tokens_completion": completion_tokens}
                    if kind == "byok":
                        mock.key_usage += b.get("fee", 0.0)
                        mock.byok_usage += cost
                    else:
                        mock.key_usage += cost
                self._send("data: " + json.dumps(final) + "\n\n")
                self._send("data: [DONE]\n\n")

        return H

