# -*- coding: utf-8 -*-
"""串行限速客户端: 全局最小请求间隔 + 429 Retry-After 退避。

实测教训:
  * Brain API 429 频繁 —— 必须合并请求、放慢节奏、串行探测;
  * 429 后 cooldown 45-60s 起步, 尊重 Retry-After;
  * 永远不要同时跑两个打 API 的脚本。

本模块把这些纪律固化成代码, 调用方不需要再各自记忆。
"""
from __future__ import annotations

import time

import requests

API_BASE = "https://api.worldquantbrain.com"


class RateLimitedClient:
    """包住 requests.Session: 所有请求走同一个节流阀(串行 + 最小间隔 + 429 退避)。"""

    def __init__(self, session: requests.Session, api_base: str = API_BASE,
                 min_interval: float = 3.0, max_429_wait: float = 90.0):
        self.session = session
        self.api_base = api_base
        self.min_interval = min_interval
        self.max_429_wait = max_429_wait
        self._last_request = 0.0

    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith("http"):
            return path_or_url
        return f"{self.api_base}{path_or_url}"

    def _pace(self) -> None:
        gap = time.time() - self._last_request
        if gap < self.min_interval:
            time.sleep(self.min_interval - gap)
        self._last_request = time.time()

    def _handle_429(self, r: requests.Response) -> None:
        wait = min(float(r.headers.get("Retry-After", 45)) + 5, self.max_429_wait)
        print(f"  [429] 限流, 等待 {wait:.0f}s")
        time.sleep(wait)

    def get(self, path_or_url: str, timeout: float = 60, retries: int = 6) -> requests.Response:
        url = self._url(path_or_url)
        for _ in range(retries):
            self._pace()
            r = self.session.get(url, timeout=timeout)
            if r.status_code == 429:
                self._handle_429(r)
                continue
            return r
        return r  # 最后一次响应(可能仍是 429), 由调用方决定

    def post(self, path_or_url: str, json: dict | None = None,
             timeout: float = 30, retries: int = 4) -> requests.Response:
        url = self._url(path_or_url)
        for _ in range(retries):
            self._pace()
            r = self.session.post(url, json=json, timeout=timeout)
            if r.status_code == 429:
                self._handle_429(r)
                continue
            return r
        return r
