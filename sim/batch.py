# -*- coding: utf-8 -*-
"""批量并发仿真 runner —— 工位④(仿真)+ ⑦(编排)的最小实现。

要点:

  * 账户并发 sim 槽有上限(MAX_CONCURRENT)。并发的是"仿真槽位";HTTP 请求仍走 RateLimitedClient 的
    全局串行节流(3s 最小间隔 + 429 退避),两层互不冲突。
  * 纪律 1 由 ledger.record_sim 强制:无 hypothesis_id 不入账。批量跑更要如此——
    一次 run_batch 只服务一个假设,防止"顺手多测几个想法"退化回无假设挖矿。
  * 提交失败/仿真 ERROR 同样入台账(alpha_id 为空,status 记原因):
    烧掉的槽位就是花掉的预算,预算诚实是归因纪律的地基。

用法:
    from brain_platform.auth import login
    from brain_platform.rate_limiter import RateLimitedClient
    from sim.batch import run_batch

    client = RateLimitedClient(login())
    jobs = [
        {"label": "sim2", "expr": "rank(fld_a)", "settings": {"region": "HKG", ...}},
        {"label": "sim3", "expr": "rank(fld_b)", "settings": {...}},
    ]
    results = run_batch(client, "H001", jobs)   # 阻塞到全部终态,逐个入台账
"""
from __future__ import annotations

import time

from brain_platform.sim_client import DEFAULT_SETTINGS

from .ledger import record_sim

MAX_CONCURRENT = 8          # 并发 sim 槽上限(按账户等级调整)


def _submit(client, expr: str, settings: dict) -> str:
    """POST 一个 REGULAR 仿真,返回进度 URL;非 2xx 抛异常。"""
    payload = {"type": "REGULAR", "settings": settings, "regular": expr}
    r = client.post("/simulations", json=payload)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"POST /simulations -> {r.status_code}: {r.text[:300]}")
    url = r.headers.get("Location")
    if not url:
        raise RuntimeError("POST /simulations 成功但无 Location 头")
    return url


def _finalize(client, hypothesis_id: str, job: dict, alpha_id: str | None,
              status: str) -> dict:
    """拉取指标(如有 alpha)、入台账、返回汇总行。"""
    isx, meta = {}, {}
    if alpha_id:
        meta = client.get(f"/alphas/{alpha_id}").json()
        isx = meta.get("is") or {}
    result = {"alpha_id": alpha_id, "status": status, "is": isx, "meta": meta}
    sim_id = record_sim(hypothesis_id, job["expr"], job["settings"], result)
    row = {"label": job["label"], "sim_id": sim_id, "alpha_id": alpha_id,
           "status": status, "is": isx}
    print(f"[DONE] {job['label']} sim_id={sim_id} alpha={alpha_id} status={status} "
          f"sharpe={isx.get('sharpe')} fitness={isx.get('fitness')} "
          f"TO={isx.get('turnover')} L/S={isx.get('longCount')}/{isx.get('shortCount')}",
          flush=True)
    return row


def run_batch(client, hypothesis_id: str, jobs: list[dict],
              max_concurrent: int = MAX_CONCURRENT,
              poll_gap: float = 2.0, timeout: float = 3600.0) -> list[dict]:
    """并发跑一批仿真(同一假设),全部终态后返回汇总列表。

    jobs 每项: {"label": 展示名, "expr": FASTEXPR, "settings": 覆盖 DEFAULT_SETTINGS 的 dict}
    返回每项: {"label", "sim_id", "alpha_id", "status", "is"};提交即失败的项
    alpha_id=None、status="SUBMIT_ERROR: ..."(同样入台账占预算)。
    """
    if not hypothesis_id or not str(hypothesis_id).strip():
        raise ValueError("纪律 1: run_batch 必须挂假设 ID。")
    queue = [{**j, "settings": {**DEFAULT_SETTINGS, **(j.get("settings") or {})}}
             for j in jobs]
    active: dict[str, dict] = {}      # label -> {job, url}
    results: list[dict] = []
    t0 = time.time()

    while (queue or active) and time.time() - t0 < timeout:
        # 补槽:有空位且队列有活就提交
        while queue and len(active) < max_concurrent:
            job = queue.pop(0)
            try:
                url = _submit(client, job["expr"], job["settings"])
            except Exception as e:                      # 提交失败也入账占预算
                print(f"[SUBMIT-FAIL] {job['label']}: {e}", flush=True)
                results.append(_finalize(client, hypothesis_id, job, None,
                                         f"SUBMIT_ERROR: {e}"[:200]))
                continue
            print(f"[SUBMIT] {job['label']}: {url}", flush=True)
            active[job["label"]] = {"job": job, "url": url}

        # 轮询在场的每一个(限速客户端保证请求间隔)
        for label in list(active):
            info = active[label]
            pr = client.get(info["url"])
            j = pr.json() if pr.status_code == 200 and pr.text.strip() else {}
            status = j.get("status")
            if status in ("COMPLETE", "WARNING"):
                results.append(_finalize(client, hypothesis_id, info["job"],
                                         j.get("alpha"), status))
                del active[label]
            elif status in ("ERROR", "FAIL"):
                print(f"[SIM-FAIL] {label}: {str(j)[:300]}", flush=True)
                results.append(_finalize(client, hypothesis_id, info["job"],
                                         j.get("alpha"), status))
                del active[label]
        time.sleep(poll_gap)

    for label in active:                                # 超时未终态的如实入账
        info = active[label]
        print(f"[TIMEOUT] {label}: {info['url']}", flush=True)
        results.append(_finalize(client, hypothesis_id, info["job"], None, "TIMEOUT"))
    return results
