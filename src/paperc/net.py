"""PRD-02: a small HTTP GET with back-off on httpx, which the pinned image has (PRD-01 FR-2).

`paperc.refs.http` (copied from Paper A) imports `requests`, which the image doesn't install, so
the PRD-02 fetchers (search counts, cipher sources, design seeds) use this instead. Only for
`net` mode targets; no key is ever sent.
"""

from __future__ import annotations

import os
import time

import httpx

# PRD-03 (Vijay, in chat, Dec 13): OpenAlex gives keyless clients a shared $0.10/day per IP, so the
# search targets get OPENALEX_API_KEY (and nothing else from .env). It is sent only to
# api.openalex.org, as the `api_key` parameter, and scrubbed from every response text, URL and error.
OPENALEX_HOST = "api.openalex.org"


def _openalex_key() -> str | None:
    k = (os.environ.get("OPENALEX_API_KEY") or "").strip()
    return k or None


def redact(text: str) -> str:
    k = _openalex_key()
    return text.replace(k, "[REDACTED]") if (k and text) else text


def with_key(url: str, params):
    k = _openalex_key()
    if k and httpx.URL(url).host == OPENALEX_HOST:
        params = {**(params or {}), "api_key": k}
    return params

UA = "paperc-search/1.0 (research tooling)"
RETRY = (202, 429, 500, 502, 503, 504)


class Response:
    def __init__(self, r: httpx.Response):
        self.status_code, self.text, self.url, self.headers = r.status_code, redact(r.text), redact(str(r.url)), r.headers

    def json(self):
        import json
        return json.loads(self.text)


def get(url: str, *, params=None, headers=None, tries: int = 6, accept_404: bool = False) -> Response | None:
    h = {"User-Agent": UA, **(headers or {})}
    params = with_key(url, params)
    delay = 2.0
    last = None
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        for attempt in range(tries):
            try:
                r = c.get(url, params=params, headers=h)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as e:
                last = redact(f"{type(e).__name__}: {e}")
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code in RETRY:
                last = redact(f"HTTP {r.status_code}: {r.text[:200]}")
                time.sleep(min(float(r.headers.get("Retry-After") or delay), 60))
                delay *= 2
                continue
            if r.status_code == 404 and accept_404:
                return None
            try:
                r.raise_for_status()
            except httpx.HTTPStatusError as e:
                raise RuntimeError(redact(f"{e}: {r.text[:300]}")) from None
            return Response(r)
    raise RuntimeError(redact(f"giving up on {url} after {tries} tries: {last}"))
