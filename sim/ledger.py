# -*- coding: utf-8 -*-
"""sim 台账 —— 纪律 1 的硬关卡: 无假设 ID, 不入账、不仿真。

每条 sim 记录必须挂在一个假设(hypotheses/Hxxx_*.md)上。这不是行政要求,
是对"数据先行挖矿"的结构性防线: 纪律靠自觉会输给惯性, 所以写进 schema。
台账用 SQLite(sim 结果 = 花预算买的证据, 不可再生)。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "ledger.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sims (
    sim_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    hypothesis_id TEXT NOT NULL CHECK(length(hypothesis_id) > 0),
    expr          TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    alpha_id      TEXT,
    status        TEXT,
    sharpe        REAL, fitness REAL, turnover REAL, returns REAL,
    drawdown      REAL, long_count INTEGER, short_count INTEGER,
    diagnosis     TEXT DEFAULT ''
);
"""


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(SCHEMA)
    return conn


def record_sim(hypothesis_id: str, expr: str, settings: dict, result: dict,
               diagnosis: str = "") -> int:
    """入账一次仿真。hypothesis_id 为空直接抛异常(硬关卡)。

    result: sim_client.run_simulation 的返回值。
    返回台账行号 sim_id。
    """
    if not hypothesis_id or not str(hypothesis_id).strip():
        raise ValueError("纪律 1: 无假设 ID 的 sim 不入台账。先写 hypotheses/Hxxx.md。")
    isx = result.get("is") or {}
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO sims (ts, hypothesis_id, expr, settings_json, alpha_id,"
            " status, sharpe, fitness, turnover, returns, drawdown,"
            " long_count, short_count, diagnosis)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.strftime("%Y-%m-%d %H:%M:%S"), hypothesis_id, expr,
             json.dumps(settings, ensure_ascii=False), result.get("alpha_id"),
             result.get("status"), isx.get("sharpe"), isx.get("fitness"),
             isx.get("turnover"), isx.get("returns"), isx.get("drawdown"),
             isx.get("longCount"), isx.get("shortCount"), diagnosis),
        )
        return cur.lastrowid


def set_diagnosis(sim_id: int, diagnosis: str) -> None:
    """补写归因(纪律 2: 归因才能续费)。归因三分法: 假设错 / 实现错 / 拥挤死。"""
    with _conn() as conn:
        conn.execute("UPDATE sims SET diagnosis=? WHERE sim_id=?", (diagnosis, sim_id))


def list_sims(hypothesis_id: str | None = None) -> list[dict]:
    with _conn() as conn:
        conn.row_factory = sqlite3.Row
        if hypothesis_id:
            rows = conn.execute(
                "SELECT * FROM sims WHERE hypothesis_id=? ORDER BY sim_id",
                (hypothesis_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM sims ORDER BY sim_id").fetchall()
    return [dict(r) for r in rows]
