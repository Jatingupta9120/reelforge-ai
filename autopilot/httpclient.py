"""Thin HTTP client used by publishers (inject a fake one in tests)."""
from __future__ import annotations

import time

import requests


class HttpError(RuntimeError):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} from {url}: {body[:500]}")
        self.status = status
        self.body = body


class HttpClient:
    def __init__(self, timeout: int = 120, retries: int = 3):
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()

    def request(self, method: str, url: str, **kw) -> requests.Response:
        kw.setdefault("timeout", self.timeout)
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.session.request(method, url, **kw)
            except requests.RequestException as e:
                last = e
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.retries - 1:
                time.sleep(2 ** attempt * 2)
                continue
            if r.status_code >= 400:
                raise HttpError(r.status_code, r.text, url)
            return r
        raise RuntimeError(f"network error calling {url}: {last}")

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def put(self, url, **kw):
        return self.request("PUT", url, **kw)
