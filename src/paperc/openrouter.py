"""PRD-03 FR-12, FR-16: the OpenRouter client (also used by PRD-06 for repair turns).

Only `net`-mode containers hold the key (PRD-01 FR-7). The key goes in the
Authorization header only; it is never logged, stored in a record or printed.
OPENROUTER_BASE_URL points the client at the mock server in `make test`.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

DEFAULT_BASE = "https://openrouter.ai/api/v1"
USER_AGENT = "paperc-harness"


class ApiError(RuntimeError):
    """A failed request. `status` is the HTTP status, or None for network errors and timeouts."""

    def __init__(self, msg: str, status: int | None = None, retry_after: float | None = None,
                 body: str | None = None):
        super().__init__(msg)
        self.status = status
        self.retry_after = retry_after
        self.body = body

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status in (408, 429) or self.status >= 500

    @property
    def fatal(self) -> bool:
        return self.status in (401, 402, 403)


@dataclass
class StreamResult:
    response: dict           # chat.completion object reassembled from the stream
    latency_s: float
    first_chunk: dict | None
    last_chunk: dict | None
    events: int
    keepalives: int
    extra: dict = field(default_factory=dict)


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("retry-after")
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        return None


class OpenRouter:
    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.base = (base_url or os.environ.get("OPENROUTER_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self._key = api_key
        self._transport = transport

    # -- plumbing ---------------------------------------------------------
    def _headers(self, auth: bool) -> dict:
        h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if auth:
            if not self._key:
                raise ApiError("OPENROUTER_API_KEY is not set (net mode only)", status=401)
            h["Authorization"] = f"Bearer {self._key}"
        return h

    def _client(self, timeout: httpx.Timeout) -> httpx.Client:
        return httpx.Client(timeout=timeout, transport=self._transport)

    def _get(self, path: str, auth: bool = False, params: dict | None = None) -> Any:
        try:
            with self._client(httpx.Timeout(60.0)) as c:
                r = c.get(self.base + path, headers=self._headers(auth), params=params)
        except httpx.HTTPError as e:
            raise ApiError(f"GET {path}: {type(e).__name__}: {e}") from e
        if r.status_code != 200:
            raise ApiError(f"GET {path}: HTTP {r.status_code}", r.status_code, _retry_after(r), r.text[:2000])
        return r.json()

    # -- public catalog (no key) -------------------------------------------
    def models(self) -> dict:
        return self._get("/models")

    def endpoints(self, slug: str) -> dict:
        return self._get(f"/models/{slug}/endpoints")

    # -- keyed ------------------------------------------------------------
    def key_info(self) -> dict:
        return self._get("/key", auth=True)

    def generation(self, gen_id: str) -> dict:
        return self._get("/generation", auth=True, params={"id": gen_id})

    def chat_stream(self, body: dict, stall_timeout: float, total_timeout: float,
                    should_stop=lambda: False) -> StreamResult:
        """POST /chat/completions with stream: true and reassemble the answer.

        A stall is `stall_timeout` seconds with no bytes at all; OpenRouter's
        ": OPENROUTER PROCESSING" keep-alive comments count as progress (FR-16).
        """
        t0 = time.monotonic()
        timeout = httpx.Timeout(connect=30.0, read=stall_timeout, write=60.0, pool=30.0)
        content: list[str] = []
        reasoning: list[str] = []
        meta: dict[str, Any] = {}
        finish_reason = native_finish = None
        usage = None
        first = last = None
        events = keepalives = 0
        try:
            with self._client(timeout) as c, c.stream(
                    "POST", self.base + "/chat/completions",
                    headers={**self._headers(True), "Content-Type": "application/json",
                             "Accept": "text/event-stream"},
                    content=json.dumps(body)) as r:
                if r.status_code != 200:
                    text = r.read().decode(errors="replace")
                    raise ApiError(f"chat: HTTP {r.status_code}", r.status_code, _retry_after(r), text[:2000])
                for line in r.iter_lines():
                    if should_stop():
                        raise ApiError("stopped by the runner (interrupt)", status=-1)
                    if time.monotonic() - t0 > total_timeout:
                        raise ApiError(f"total timeout {total_timeout:.0f}s exceeded")
                    if not line:
                        continue
                    if line.startswith(":"):
                        keepalives += 1
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    events += 1
                    first = first or chunk
                    last = chunk
                    if "error" in chunk:
                        err = chunk["error"] or {}
                        code = err.get("code")
                        raise ApiError(f"chat: stream error {code}: {err.get('message')}",
                                       code if isinstance(code, int) else 502, body=json.dumps(err)[:2000])
                    for k in ("id", "model", "provider", "created", "system_fingerprint"):
                        if chunk.get(k) is not None:
                            meta.setdefault(k, chunk[k])
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content"):
                            content.append(d["content"])
                        if d.get("reasoning"):
                            reasoning.append(d["reasoning"])
                        if ch.get("finish_reason"):
                            finish_reason = ch["finish_reason"]
                        if ch.get("native_finish_reason"):
                            native_finish = ch["native_finish_reason"]
        except ApiError:
            raise
        except httpx.TimeoutException as e:
            raise ApiError(f"chat: stalled or timed out ({type(e).__name__})") from e
        except httpx.HTTPError as e:
            raise ApiError(f"chat: {type(e).__name__}: {e}") from e
        except json.JSONDecodeError as e:
            raise ApiError(f"chat: bad stream chunk: {e}") from e
        if finish_reason is None:
            # The stream closed before the provider finished: not a completed answer.
            raise ApiError("chat: stream ended without a finish_reason")
        response = {
            **meta,
            "object": "chat.completion",
            "choices": [{"index": 0, "finish_reason": finish_reason, "native_finish_reason": native_finish,
                         "message": {"role": "assistant", "content": "".join(content),
                                     **({"reasoning": "".join(reasoning)} if reasoning else {})}}],
            "usage": usage,
        }
        return StreamResult(response, time.monotonic() - t0, first, last, events, keepalives)
