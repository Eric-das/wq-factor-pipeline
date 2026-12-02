# wq-factor-pipeline

一条假设驱动的因子研究流水线,跑在 WorldQuant BRAIN 的 API 上。

它解决的问题:批量生成表达式再回测("数据先行挖矿")产出快,但做出来的因子彼此高度相关,过不了相关性检查。这条流水线把顺序反过来,先写下可证伪的经济假设,再去找字段、写表达式、花仿真预算,并且用代码而不是自觉来强制这个顺序。

本仓库只有框架代码。因子表达式、仿真结果、假设文档和平台数据不在这里。

## 流水线

```
数据字段 → 变换 → 经济假设 → 表达式 → 仿真 → 评估(指标 / 相关性) → 因子库
  (1)      (2)      (3)       (4)      (5)          (6)              (7)
```

| 目录 | 环节 | 职责 |
|---|---|---|
| `brain_platform/` | 基础设施 | 认证、串行限速与 429 退避、单发仿真与轮询、提交检查解析、数据目录 API |
| `catalog/` | 1 | 字段目录的只读查询:按假设关键词找候选字段,查字段在哪些 region / delay / universe 可用 |
| `hypotheses/` | 3 | 每个假设一个 Markdown 文件:陈述、可证伪条件、状态、证据链 |
| `expressions/` | 2、4 | 变换积木库。每块积木都要写明它解决什么问题,讲不出理由的不收 |
| `sim/` | 5 | 并发批量仿真、仿真台账、账户全量 alpha 的本地镜像 |
| `evaluation/` | 6 | 解析平台返回的提交检查,给出是否被硬门槛拦住的结论 |
| `library/` | 7 | 通过关卡的候选因子及其所属假设 |

## 三条纪律

1. **没有假设就不仿真。** 台账里每条仿真记录都必须带假设 ID,`sim/ledger.py` 对空 ID 直接抛异常,`sim/batch.py` 一次只服务一个假设。
2. **失败要归因,归因后才有下一轮预算。** 每个假设每轮仿真数有上限,用完必须在假设文件里写下归因:假设错、实现错,或者假设成立但已经拥挤。
3. **被证伪的假设留档。** 状态改成 `FALSIFIED` 后文件不删,防止同一个想法换个写法再烧一遍预算。

假设的状态流转:

```
PROPOSED → TESTING → SUPPORTED    证据支持
                   → FALSIFIED    被证伪,留档
                   → CROWDED      假设成立,但与平台已有因子相关性过高
```

## 几个设计取舍

- **提交检查不在本地复现。** 平台的多个门槛是动态的,随因子自身指标和所在 region / delay 变化。`brain_platform/check_parser.py` 直接读平台返回的检查结果,门槛值读每个因子自己的 `limit`,不写死常数。
- **限速写进客户端。** `RateLimitedClient` 把最小请求间隔、429 后按 `Retry-After` 退避、串行请求固化成代码,调用方不用各自处理。
- **本地镜像只是缓存。** `sim/alpha_mirror.py` 把账户全部 alpha 摊平存进 SQLite,每行带 `fetched_at`。平台才是事实来源,回答数据问题前先 `sync()`。
- **Sharpe 有五个口径。** 全窗、近两年、子 universe、可投资性约束、风险中性化,镜像表分列保存,引用时要说明是哪一个。
- **稀疏事件信号用 `trade_when`。** 给非事件股票赋 0 的话,组中性化减去均值后 0 会变成实际仓位。`expressions/blocks.py` 的 `event_hold` 让非事件股票保持 NaN,不参与中性化。

## 使用

需要 Python 3.10 以上和一个 BRAIN 账号。字段目录查询(`catalog/`)另需一个已经入库了目录元数据的 PostgreSQL。

```bash
pip install -r requirements.txt
cp .env.example .env    # 填入自己的账号和数据库配置
```

```python
from brain_platform.auth import login
from brain_platform.rate_limiter import RateLimitedClient
from expressions import blocks
from evaluation.gates import evaluate
from sim.batch import run_batch

client = RateLimitedClient(login())

# 表达式由积木组装;字段名换成你自己假设里用到的字段
expr = blocks.event_hold(
    open_cond=blocks.event_flag("<step_field>"),
    alpha_expr="rank(<signal>) - 0.5",
    exit_cond="ts_sum(" + blocks.event_flag("<step_field>") + ", 20) < 1",
)

# 必须挂在一个假设上;先写 hypotheses/H001_xxx.md
results = run_batch(client, "H001", [{"label": "sim1", "expr": expr, "settings": {}}])

for r in results:
    print(r["label"], evaluate(r["is"])["summary"])
```

新假设从 `hypotheses/TEMPLATE.md` 复制一份开始写。

## 说明

- 本项目与 WorldQuant 没有隶属关系。使用 BRAIN API 需遵守平台的用户协议。
- 凭据只从环境变量或本地文件读取,`.env` 和 `brain_credentials.txt` 已在 `.gitignore` 中排除。
- 运行时生成的 SQLite 文件(台账、镜像、因子库)同样被排除,不要提交。
