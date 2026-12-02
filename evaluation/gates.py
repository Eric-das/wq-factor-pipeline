# -*- coding: utf-8 -*-
"""第 6 环: 评估关卡。平台原生 14 维 check 的判定 + 失败归因脚手架。

关卡哲学: 多个门槛是动态的(ladder/子池限随
alpha 自身 sharpe 缩放), 本地无法复现 —— 平台自己的判定是唯一可靠预检。
所以本模块不重造轮子, 直接解析平台返回的 checks。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from brain_platform.check_parser import parse_checks  # noqa: E402

# 归因三分法(纪律 2)
DIAGNOSIS_KINDS = ("假设错", "实现错", "拥挤死")


def evaluate(is_block: dict) -> dict:
    """输入 alpha 元数据的 is 段, 输出关卡判定摘要。"""
    res = parse_checks(is_block.get("checks") or [])
    metrics = {k: is_block.get(k) for k in
               ("sharpe", "fitness", "turnover", "returns", "drawdown",
                "longCount", "shortCount")}
    return {
        "blocked": res.blocked,
        "fails": [c.get("name") for c in res.fails],
        "pending": res.pending,
        "warnings": res.warnings,
        "ht_theme_qualified": res.ht_theme_qualified,
        "summary": res.summary(),
        "metrics": metrics,
    }


def compare(baseline: dict, current: dict, keys=("sharpe", "fitness", "turnover",
                                                 "longCount", "shortCount")) -> list[str]:
    """对比两轮 sim 的关键指标, 输出人类可读的变化行(辅助归因)。"""
    lines = []
    for k in keys:
        b, c = baseline.get(k), current.get(k)
        lines.append(f"{k}: {b} -> {c}")
    return lines
