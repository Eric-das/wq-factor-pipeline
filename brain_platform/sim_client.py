# -*- coding: utf-8 -*-
"""单发仿真: POST /simulations → 轮询进度 → 抓取 alpha 指标。

流程:
  1. POST /simulations, 成功返回 201 + Location 头(进度 URL);
  2. 轮询进度 URL: status 依次为 None/RUNNING → COMPLETE / WARNING / ERROR / FAIL;
     COMPLETE 和 WARNING 都会给 alpha id(WARNING = 仿真成功但有 check 警告);
  3. GET /alphas/{id} 拿完整指标(is.sharpe / fitness / turnover / checks ...)。
"""
from __future__ import annotations

import time

from .rate_limiter import RateLimitedClient

# 默认仿真配置: USA / TOP3000 / delay1 / 子行业中性化。
# decay=0: 衰减结构应写进表达式(由假设推导), 不靠平台参数硬扛。
DEFAULT_SETTINGS = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000",
    "delay": 1, "decay": 0, "neutralization": "SUBINDUSTRY", "truncation": 0.05,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "language": "FASTEXPR", "visualization": False,
}


class SimulationError(RuntimeError):
    pass


def run_simulation(client: RateLimitedClient, expr: str,
                   settings: dict | None = None,
                   poll_interval: float = 6.0, max_polls: int = 100) -> dict:
    """提交一个 REGULAR 仿真并等待完成。返回 {alpha_id, status, is, meta}。"""
    payload = {
        "type": "REGULAR",
        "settings": {**DEFAULT_SETTINGS, **(settings or {})},
        "regular": expr,
    }
    r = client.post("/simulations", json=payload)
    if r.status_code not in (200, 201):
        raise SimulationError(f"POST /simulations -> {r.status_code}: {r.text[:400]}")
    progress_url = r.headers.get("Location")
    print(f"[SIM] 已提交: {progress_url}")

    alpha_id, status = None, None
    for i in range(max_polls):
        time.sleep(poll_interval)
        pr = client.get(progress_url)
        j = pr.json() if pr.status_code == 200 and pr.text.strip() else {}
        status = j.get("status")
        if status in ("COMPLETE", "WARNING"):
            alpha_id = j.get("alpha")
            print(f"[SIM] poll{i}: {status} alpha_id={alpha_id}")
            break
        if status in ("ERROR", "FAIL"):
            raise SimulationError(f"仿真失败 {status}: {str(j)[:400]}")
        if i % 5 == 0:
            print(f"[SIM] poll{i}: status={status}")
    if not alpha_id:
        raise SimulationError("轮询超时, 未拿到 alpha id")

    time.sleep(2)
    meta = client.get(f"/alphas/{alpha_id}").json()
    return {"alpha_id": alpha_id, "status": status,
            "is": meta.get("is") or {}, "meta": meta}
