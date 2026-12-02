# -*- coding: utf-8 -*-
"""第 7 环: alpha library —— 通过关卡的候选与谱系。

与 sim 台账的分工: 台账记"烧过的每一发"(含失败), library 只收
值得追踪的候选及其假设谱系。stage 生命周期:
    CANDIDATE(过冒烟) → QUALIFIED(过 14 维硬门) → SUBMITTED → ACTIVE
失败不进 library —— 失败的归宿是台账 diagnosis 字段和假设文件的证据链。
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "library.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS alphas (
    alpha_id      TEXT PRIMARY KEY,
    hypothesis_id TEXT NOT NULL,
    sim_ledger_id INTEGER,
    expr          TEXT NOT NULL,
    stage         TEXT NOT NULL DEFAULT 'CANDIDATE',
    sharpe        REAL, fitness REAL, turnover REAL,
    created       TEXT NOT NULL,
    notes         TEXT DEFAULT ''
);
"""


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(SCHEMA)
    return conn


def add_candidate(alpha_id: str, hypothesis_id: str, expr: str,
                  sim_ledger_id: int | None = None,
                  metrics: dict | None = None, notes: str = "") -> None:
    m = metrics or {}
    with _conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO alphas (alpha_id, hypothesis_id, sim_ledger_id,"
            " expr, stage, sharpe, fitness, turnover, created, notes)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (alpha_id, hypothesis_id, sim_ledger_id, expr, "CANDIDATE",
             m.get("sharpe"), m.get("fitness"), m.get("turnover"),
             time.strftime("%Y-%m-%d %H:%M:%S"), notes),
        )


def set_stage(alpha_id: str, stage: str) -> None:
    with _conn() as conn:
        conn.execute("UPDATE alphas SET stage=? WHERE alpha_id=?", (stage, alpha_id))


def all_alphas() -> list[dict]:
    with _conn() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM alphas ORDER BY created").fetchall()
    return [dict(r) for r in rows]
