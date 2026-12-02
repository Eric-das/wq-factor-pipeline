# -*- coding: utf-8 -*-
"""平台镜像 —— 把账户全量 alpha 拉进本地表, 供离线查询。

为什么存在: 只有 `sims` 表(本流水线自己跑的 sim)时, 容易把"台账"当成"世界":
账户里的 alpha 远多于台账覆盖的部分, 据此回答"手上有什么"会答反。另外
`sims.sharpe` 是单列, 把平台上并存的五个 sharpe 口径(全窗/近2年/子universe/
investability/风险中性化)压成一个标量, 且不带窗口标签; 提交门 limit 又随盘口
变化, 记常数必错。

**本表是缓存, 不是事实来源。** 事实来源永远是平台。`fetched_at` 是这行数据的
保质期标签: 回答数据类问题前先 sync(), 别拿隔夜的镜像当实测。

list 端点 `/users/self/alphas` 单页即返回完整 payload(checks/riskNeutralized/
investabilityConstrained/settings/表达式), 页上限 100。
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

DB_PATH = Path(__file__).resolve().parent / "ledger.sqlite"
PAGE_SIZE = 100

SCHEMA = """
CREATE TABLE IF NOT EXISTS alphas (
    alpha_id       TEXT PRIMARY KEY,
    date_created   TEXT, date_submitted TEXT,
    status         TEXT, stage TEXT, grade TEXT, type TEXT, origin TEXT,

    -- 盘口(settings): 任何指标脱离盘口都没有意义
    region         TEXT, universe TEXT, delay INTEGER, decay INTEGER,
    neutralization TEXT, truncation REAL, pasteurization TEXT,
    nan_handling   TEXT, unit_handling TEXT, language TEXT, instrument_type TEXT,
    is_start       TEXT, is_end TEXT,          -- ★ 窗口: 引 sharpe 必须带

    code           TEXT, operator_count INTEGER,

    -- 五个 sharpe 口径并存(只引 sharpe 会误导)
    sharpe         REAL,   -- is.sharpe, 全窗
    sharpe_2y      REAL,   -- checks LOW_2Y_SHARPE.value, 近 2 年
    sharpe_sub     REAL,   -- checks LOW_SUB_UNIVERSE_SHARPE.value
    sharpe_inv     REAL,   -- is.investabilityConstrained.sharpe
    sharpe_rn      REAL,   -- is.riskNeutralized.sharpe ★ 归零=风险暴露非alpha

    fitness        REAL, turnover REAL, returns REAL, drawdown REAL,
    margin         REAL, pnl REAL, book_size REAL,
    long_count     INTEGER, short_count INTEGER,
    os_sharpe      REAL, os_fitness REAL,

    -- 门槛随区域变, 必须逐 alpha 存, 不许记常数
    limit_sharpe   REAL, limit_fitness REAL, limit_sub_sharpe REAL,
    limit_2y_sharpe REAL,

    self_corr      REAL, self_corr_result TEXT,
    prod_corr      REAL, prod_corr_result TEXT,

    checks_json    TEXT, settings_json TEXT, classifications_json TEXT,
    pyramids_json  TEXT,
    fetched_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alphas_region  ON alphas(region);
CREATE INDEX IF NOT EXISTS idx_alphas_status  ON alphas(status);
CREATE INDEX IF NOT EXISTS idx_alphas_sharpe  ON alphas(sharpe);
CREATE INDEX IF NOT EXISTS idx_alphas_created ON alphas(date_created);
"""

# sims 的指标列 = 跑那天的快照(保留作史料); 查当前指标一律走 alphas。
VIEW = """
DROP VIEW IF EXISTS v_sims;
CREATE VIEW v_sims AS
SELECT s.sim_id, s.ts AS run_ts, s.hypothesis_id, s.diagnosis,
       s.alpha_id, a.region, a.universe, a.delay, a.neutralization, a.decay,
       a.is_start, a.is_end,
       s.sharpe AS sharpe_at_run,
       a.sharpe, a.sharpe_2y, a.sharpe_sub, a.sharpe_inv, a.sharpe_rn,
       a.limit_sharpe, a.fitness, a.turnover, a.returns, a.drawdown,
       a.self_corr, a.self_corr_result, a.prod_corr, a.prod_corr_result,
       a.status, a.code, a.fetched_at
FROM sims s LEFT JOIN alphas a ON a.alpha_id = s.alpha_id
ORDER BY s.sim_id;
"""

_COLS = [
    "alpha_id", "date_created", "date_submitted", "status", "stage", "grade",
    "type", "origin", "region", "universe", "delay", "decay", "neutralization",
    "truncation", "pasteurization", "nan_handling", "unit_handling", "language",
    "instrument_type", "is_start", "is_end", "code", "operator_count",
    "sharpe", "sharpe_2y", "sharpe_sub", "sharpe_inv", "sharpe_rn",
    "fitness", "turnover", "returns", "drawdown", "margin", "pnl", "book_size",
    "long_count", "short_count", "os_sharpe", "os_fitness",
    "limit_sharpe", "limit_fitness", "limit_sub_sharpe", "limit_2y_sharpe",
    "self_corr", "self_corr_result", "prod_corr", "prod_corr_result",
    "checks_json", "settings_json", "classifications_json", "pyramids_json",
    "fetched_at",
]


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def flatten(a: dict, fetched_at: str) -> dict[str, Any]:
    """把一条 API alpha 记录摊平成 alphas 表的一行。"""
    st = a.get("settings") or {}
    isx = a.get("is") or {}
    osx = a.get("os") or {}
    reg = a.get("regular") or {}
    checks = {c.get("name"): c for c in (isx.get("checks") or [])}

    def ck(name: str, key: str = "value"):
        return (checks.get(name) or {}).get(key)

    return {
        "alpha_id": a.get("id"),
        "date_created": a.get("dateCreated"),
        "date_submitted": a.get("dateSubmitted"),
        "status": a.get("status"), "stage": a.get("stage"),
        "grade": a.get("grade"), "type": a.get("type"), "origin": a.get("origin"),
        "region": st.get("region"), "universe": st.get("universe"),
        "delay": st.get("delay"), "decay": st.get("decay"),
        "neutralization": st.get("neutralization"),
        "truncation": st.get("truncation"),
        "pasteurization": st.get("pasteurization"),
        "nan_handling": st.get("nanHandling"),
        "unit_handling": st.get("unitHandling"),
        "language": st.get("language"),
        "instrument_type": st.get("instrumentType"),
        "is_start": st.get("startDate"), "is_end": st.get("endDate"),
        "code": reg.get("code"), "operator_count": reg.get("operatorCount"),
        "sharpe": isx.get("sharpe"),
        "sharpe_2y": ck("LOW_2Y_SHARPE"),
        "sharpe_sub": ck("LOW_SUB_UNIVERSE_SHARPE"),
        "sharpe_inv": (isx.get("investabilityConstrained") or {}).get("sharpe"),
        "sharpe_rn": (isx.get("riskNeutralized") or {}).get("sharpe"),
        "fitness": isx.get("fitness"), "turnover": isx.get("turnover"),
        "returns": isx.get("returns"), "drawdown": isx.get("drawdown"),
        "margin": isx.get("margin"), "pnl": isx.get("pnl"),
        "book_size": isx.get("bookSize"),
        "long_count": isx.get("longCount"), "short_count": isx.get("shortCount"),
        "os_sharpe": osx.get("sharpe"), "os_fitness": osx.get("fitness"),
        "limit_sharpe": ck("LOW_SHARPE", "limit"),
        "limit_fitness": ck("LOW_FITNESS", "limit"),
        "limit_sub_sharpe": ck("LOW_SUB_UNIVERSE_SHARPE", "limit"),
        "limit_2y_sharpe": ck("LOW_2Y_SHARPE", "limit"),
        "self_corr": ck("SELF_CORRELATION"),
        "self_corr_result": ck("SELF_CORRELATION", "result"),
        "prod_corr": ck("PROD_CORRELATION"),
        "prod_corr_result": ck("PROD_CORRELATION", "result"),
        "checks_json": json.dumps(isx.get("checks"), ensure_ascii=False),
        "settings_json": json.dumps(st, ensure_ascii=False),
        "classifications_json": json.dumps(a.get("classifications"), ensure_ascii=False),
        "pyramids_json": json.dumps(a.get("pyramids"), ensure_ascii=False),
        "fetched_at": fetched_at,
    }


def upsert(rows: list[dict]) -> int:
    ph = ",".join("?" * len(_COLS))
    sql = f"INSERT OR REPLACE INTO alphas ({','.join(_COLS)}) VALUES ({ph})"
    with _conn() as conn:
        conn.executemany(sql, [[r.get(c) for c in _COLS] for r in rows])
        conn.executescript(VIEW)
    return len(rows)


# 平台硬限制: offset 超过 1000 报 400("Cannot display more than the first 1,000
# alphas")。alpha 数超过 1000 的账户必须按 dateCreated 递归二分成 ≤1000 的分片再翻页。
OFFSET_CAP = 1000
TZ = "-04:00"          # 平台 dateCreated 用美东偏移, 上下界统一即可
FMT = "%Y-%m-%dT%H:%M:%S"


def _q(start: datetime, end: datetime) -> str:
    """左闭右开的日期过滤串, 保证分片拼接无缝无重。"""
    return (f"dateCreated%3E={start.strftime(FMT)}{TZ}"
            f"&dateCreated%3C{end.strftime(FMT)}{TZ}")


def _count(get_func: Callable[[str], Any], qs: str) -> int:
    r = get_func(f"/users/self/alphas?limit=1&offset=0&{qs}")
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("count", 0)


def _shards(get_func, start: datetime, end: datetime, *, depth: int = 0,
            progress: bool = True) -> list[tuple[datetime, datetime, int]]:
    """递归二分日期区间, 直到每片 ≤ OFFSET_CAP。返回 (start, end, count)。"""
    n = _count(get_func, _q(start, end))
    if n == 0:
        return []
    if n <= OFFSET_CAP or (end - start) <= timedelta(hours=1):
        if n > OFFSET_CAP:
            print(f"  [警告] 分片 {start:%Y-%m-%d %H:%M}~{end:%Y-%m-%d %H:%M} "
                  f"仍有 {n} 支 > {OFFSET_CAP}, 将只取前 {OFFSET_CAP} 支")
        return [(start, end, n)]
    mid = start + (end - start) / 2
    if progress:
        print(f"  [分片] {'  ' * depth}{start:%Y-%m-%d}~{end:%Y-%m-%d} = {n} 支, 二分")
    return (_shards(get_func, start, mid, depth=depth + 1, progress=progress)
            + _shards(get_func, mid, end, depth=depth + 1, progress=progress))


def sync(get_func: Callable[[str], Any], *, page_size: int = PAGE_SIZE,
         progress: bool = True) -> dict:
    """全量拉取账户 alpha 并 upsert。get_func = 限速客户端的 .get。

    幂等: 主键 alpha_id, 重复 sync 只刷新不重复。逐分片 upsert, 中途失败
    已拉到的不丢。
    """
    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S")
    total = _count(get_func, "")
    # 账户最早一支的创建时间 = 扫描下界
    r = get_func("/users/self/alphas?limit=1&offset=0&order=dateCreated")
    first = (r.json().get("results") or [{}])[0].get("dateCreated")
    lo = datetime.strptime(first[:19], FMT) - timedelta(days=1)
    hi = datetime.now() + timedelta(days=1)
    if progress:
        print(f"[sync] 账户 {total} 支, 扫描区间 {lo:%Y-%m-%d} ~ {hi:%Y-%m-%d}")

    shards = _shards(get_func, lo, hi, progress=progress)
    if progress:
        print(f"[sync] 切成 {len(shards)} 个分片, 开始翻页")

    seen: set[str] = set()
    for i, (s, e, n) in enumerate(shards, 1):
        rows = []
        for off in range(0, min(n, OFFSET_CAP), page_size):
            rr = get_func(f"/users/self/alphas?limit={page_size}&offset={off}"
                          f"&order=-dateCreated&{_q(s, e)}")
            if rr.status_code != 200:
                raise RuntimeError(f"HTTP {rr.status_code} @ {s:%F} off {off}: "
                                   f"{rr.text[:200]}")
            for a in rr.json().get("results") or []:
                rows.append(flatten(a, fetched_at))
                seen.add(a["id"])
        upsert(rows)
        if progress:
            print(f"  [{i:>2}/{len(shards)}] {s:%Y-%m-%d}~{e:%Y-%m-%d} "
                  f"取 {len(rows):>4} 支 → 累计 {len(seen)}/{total}")
    return {"fetched_at": fetched_at, "reported_count": total,
            "upserted": len(seen), "shards": len(shards)}


def stale_minutes() -> float | None:
    """镜像最新一行距今多少分钟。回答数据类问题前用它自检新鲜度。"""
    with _conn() as conn:
        row = conn.execute("SELECT MAX(fetched_at) FROM alphas").fetchone()
    if not row or not row[0]:
        return None
    return (time.time() - time.mktime(time.strptime(row[0], "%Y-%m-%d %H:%M:%S"))) / 60


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from brain_platform.auth import login
    from brain_platform.rate_limiter import RateLimitedClient

    client = RateLimitedClient(login())
    print("[sync] 开始全量拉取账户 alpha ...")
    print(sync(client.get))
