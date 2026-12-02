# -*- coding: utf-8 -*-
"""变换积木库: 每块积木 = 一个 FASTEXPR 代码片段生成器 + 它解决的问题。

设计原则: 积木不是变换模板的穷举, 每块必须注明
"解决什么问题 / 由哪个假设或教训推导而来"。讲不出理由的积木不收录。
"""
from __future__ import annotations


def event_flag(step_field: str) -> str:
    """事件探测: 阶梯函数(如季度 actual)发生跳变的那天 = 事件日。

    解决的问题: 低频数据没有"事件日"字段, 但阶梯跳变本身就是事件标记。
    参数警告: 下游窗口必须显著短于事件自然周期(季度=63 交易日),
    否则过滤器形同虚设。
    """
    return f"if_else(abs(ts_delta({step_field}, 1)) > 0, 1, 0)"


def coverage_flag(number_field: str, min_analysts: int = 3) -> str:
    """覆盖度过滤: 要求至少 N 个分析师, 排除估计不可靠的低覆盖票。

    解决的问题: 分歧度(std/high-low)在 1-2 个分析师时无意义,
    SUE 分母会爆炸。
    """
    return f"if_else({number_field} >= {min_analysts}, 1, 0)"


def sue_lines(actual_field: str, mean_field: str,
              high_field: str, low_field: str, floor: float = 0.001) -> list[str]:
    """标准化盈利惊喜 SUE = (actual - consensus) / dispersion, 多语句版本。

    除以分歧度而非价格: 同样的 beat, 在分析师高度一致时信息量大
    (所有人都错了), 分歧大时信息量小。顺带编织进 dispersion 假设。
    floor 防止零分歧股票的除零爆炸。FASTEXPR 用分号连接中间变量。
    """
    return [
        f"disp = max({high_field} - {low_field}, {floor})",
        f"sue = ({actual_field} - {mean_field}) / disp",
    ]


def event_hold(open_cond: str, alpha_expr: str, exit_cond: str) -> str:
    """事件持有结构: trade_when(开仓条件, 信号, 平仓条件)。

    解决的问题: 零仓位陷阱——稀疏事件信号里给
    非事件股票赋 0, 组中性化减均值后 0 变成活跃仓位, 组合大部分
    仓位成了中性化残渣。trade_when 让非事件股票保持 NaN,
    根本不参与中性化。这是 if_else(cond, x, 0) 做不到的。
    """
    return f"trade_when({open_cond}, {alpha_expr}, {exit_cond})"
