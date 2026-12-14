"""PRD-02: a small HTTP GET with back-off on httpx, which the pinned image has (PRD-01 FR-2).

`paperc.refs.http` (copied from Paper A) imports `requests`, which the image doesn't install, so
the PRD-02 fetchers (search counts, cipher sources, design seeds) use this instead. Only for
`net` mode targets; no key is ever sent.
"""

from __future__ import annotations

import time

import httpx

UA = "paperc-search/1.0 (research tooling)"
RETRY = (202, 429, 500, 502, 503, 504)


class Response:
    def __init__(self, r: httpx.Response):
        self.status_code, self.text, self.url, self.headers = r.status_code, r.text, str(r.url), r.headers

    def json(self):
        import json
        return json.loads(self.text)


def get(url: str, *, params=None, headers=None, tries: int = 6, accept_404: bool = False) -> Response | None:
    h = {"User-Agent": UA, **(headers or {})}
    delay = 2.0
    last = None
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        for attempt in range(tries):
            try:
                r = c.get(url, params=params, headers=h)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as e:
                last = e
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code in RETRY:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(float(r.headers.get("Retry-After") or delay), 60))
                delay *= 2
                continue
            if r.status_code == 404 and accept_404:
                return None
            r.raise_for_status()
            return Response(r)
    raise RuntimeError(f"giving up on {url} after {tries} tries: {last}")
