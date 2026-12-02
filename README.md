# wq-factor-pipeline

A factor research pipeline for the WorldQuant BRAIN API. Every simulation must belong to a written hypothesis.

## Why

Generating expressions in bulk and backtesting them is fast, but the factors that come out tend to be close copies of each other, so they fail the correlation checks. I call that approach data-first mining.

This pipeline works the other way round. You write a testable economic hypothesis first, and only then do you look for fields, build an expression and spend simulation budget. The code enforces that order. It does not depend on self-discipline.

This repository holds framework code only. It has no factor expressions, no simulation results, no hypothesis notes and no platform data.

## Pipeline

```
data field → transform → hypothesis → expression → simulation → evaluation → library
   (1)          (2)         (3)          (4)           (5)           (6)        (7)
```

| Folder | Stage | What it does |
|---|---|---|
| `brain_platform/` | base | Login, a rate-limited client with 429 backoff, single simulations, check parsing, the data catalogue API |
| `catalog/` | 1 | Read-only field search: find candidate fields by keyword, and see where a field is available |
| `hypotheses/` | 3 | One Markdown file per hypothesis: statement, what would prove it wrong, status, evidence |
| `expressions/` | 2, 4 | Building blocks for expressions. Each block states the problem it solves |
| `sim/` | 5 | Batch runner, simulation ledger, local mirror of every alpha in the account |
| `evaluation/` | 6 | Reads the platform's submission checks and reports whether a hard gate blocks the alpha |
| `library/` | 7 | Candidates that passed the gates, each linked to its hypothesis |

## Three rules

**1. No hypothesis, no simulation.** Each ledger row carries a hypothesis ID. `sim/ledger.py` raises an error on an empty ID, and `sim/batch.py` serves one hypothesis per run.

**2. Explain a failure before you spend more.** Each round has a cap on simulations. When the budget is gone, you write down the cause in the hypothesis file before the next round opens: the hypothesis was wrong, the build was wrong, or the idea works but is already crowded.

**3. Keep hypotheses that were proved wrong.** The status changes to `FALSIFIED` and the file stays. It stops the same idea coming back in a new form and burning budget again.

A hypothesis moves through these states:

```
PROPOSED → TESTING → SUPPORTED    the evidence supports it
                   → FALSIFIED    proved wrong, kept on file
                   → CROWDED      it works, but correlates too closely with existing factors
```

## Design choices

**Submission checks are not rebuilt locally.** Several of the platform's limits move with the alpha's own metrics and with its region and delay, so a copy of those rules kept in local code would drift out of date. `brain_platform/check_parser.py` reads the platform's own check results instead. Each limit comes from the alpha's `limit` value.

**Rate limiting lives in the client.** `RateLimitedClient` sends one request at a time with a minimum gap. After a 429 it waits for the time given in `Retry-After`. Callers do not handle any of this.

**The local mirror is a cache.** `sim/alpha_mirror.py` flattens every alpha in the account into SQLite and stamps each row with `fetched_at`. The platform stays the source of truth. Run `sync()` before you answer a question about the data.

**Sharpe has five versions.** The platform reports full-window, two-year, sub-universe, investability-constrained and risk-neutralised Sharpe. The mirror stores each in its own column, so a figure is never quoted without saying which one it is.

**Sparse event signals use `trade_when`.** If you set non-event stocks to 0, group neutralisation subtracts the group mean and those zeros turn into real positions, which can end up as most of the book. `event_hold` in `expressions/blocks.py` leaves non-event stocks as NaN, so they stay out of neutralisation.

## Usage

You need Python 3.10 or later and a BRAIN account. The field search in `catalog/` also needs a PostgreSQL database that already holds the catalogue metadata.

```bash
pip install -r requirements.txt
cp .env.example .env    # then fill in your own account and database settings
```

```python
from brain_platform.auth import login
from brain_platform.rate_limiter import RateLimitedClient
from expressions import blocks
from evaluation.gates import evaluate
from sim.batch import run_batch

client = RateLimitedClient(login())

# Build the expression from blocks. Replace the placeholders with the
# fields your own hypothesis uses.
expr = blocks.event_hold(
    open_cond=blocks.event_flag("<step_field>"),
    alpha_expr="rank(<signal>) - 0.5",
    exit_cond="ts_sum(" + blocks.event_flag("<step_field>") + ", 20) < 1",
)

# The run must belong to a hypothesis. Write hypotheses/H001_xxx.md first.
results = run_batch(client, "H001", [{"label": "sim1", "expr": expr, "settings": {}}])

for r in results:
    print(r["label"], evaluate(r["is"])["summary"])
```

To start a new hypothesis, copy `hypotheses/TEMPLATE.md`. The template and the code comments are in Chinese.

## Notes

- This project is not affiliated with WorldQuant. Follow the platform's terms when you use the BRAIN API.
- Credentials are read from an environment variable or a local file. `.gitignore` excludes `.env` and `brain_credentials.txt`.
- The SQLite files created at run time are excluded too. Do not commit them.

## Licence

MIT. See [LICENSE](LICENSE).
