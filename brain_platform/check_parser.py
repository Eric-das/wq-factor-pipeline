"""Platform-native submission pre-check.

``GET /alphas/{id}/check`` evaluates the same checks the platform applies at
submit time. Several cutoffs are dynamic (they scale with the alpha's own
metrics or depend on its region/delay), so they cannot be reproduced locally:
the platform's own verdict is the only reliable pre-check.

The platform returns different check batteries depending on how it classifies
the alpha. ``parse_checks()`` handles the union: whichever names come back are
classified as hard gate / soft gate.

Policy:
  * an explicit hard-gate FAIL blocks the submit attempt: the platform would
    reject it anyway, and a wasted attempt burns the daily quota;
  * PENDING (correlation compute in flight) does not block here: correlation
    has its own resolution path (``fetch_prodcorr``);
  * an UNRESOLVED fetch (rate-limited / empty-200 forever) does not block:
    the platform re-runs the identical checks at submit time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

# Hard gates: any FAIL here == the submit endpoint will reject.
HARD_GATES = frozenset({
    "LOW_SHARPE",
    "LOW_FITNESS",
    "LOW_TURNOVER",
    "HIGH_TURNOVER",
    "CONCENTRATED_WEIGHT",
    "LOW_SUB_UNIVERSE_SHARPE",
    "IS_LADDER_SHARPE",
    "OLD_SIMULATION",
    "SELF_CORRELATION",
    "PROD_CORRELATION",
    "DATA_DIVERSITY",
    "REGULAR_SUBMISSION",
    # alternative battery: replaces IS_LADDER_SHARPE
    "LOW_2Y_SHARPE",
})

# Payout/eligibility multipliers — WARNING is their normal pre-submit state.
SOFT_GATES = frozenset({
    "MATCHES_PYRAMID",
    "MATCHES_THEMES",
    "OSMOSIS_ALLOCATION",
    # alternative battery: high-turnover theme qualification trio
    "HT_TURNOVER",
    "HT_HIGH_TURNOVER_RETURNS_RATIO",
    "HT_PNL_REALIZATION_HORIZON",
})

# The HT trio, kept separately queryable: all three non-WARNING == the alpha
# qualifies for the high-turnover theme.
HT_THEME_CHECKS = frozenset({
    "HT_TURNOVER",
    "HT_HIGH_TURNOVER_RETURNS_RATIO",
    "HT_PNL_REALIZATION_HORIZON",
})


@dataclass
class PlatformCheckResult:
    fails: list[dict] = field(default_factory=list)      # hard-gate FAILs
    pending: list[str] = field(default_factory=list)     # async, not resolved yet
    warnings: list[str] = field(default_factory=list)    # soft-gate WARNINGs
    quota_used: int | None = None                        # REGULAR_SUBMISSION value
    quota_limit: int | None = None                       # REGULAR_SUBMISSION limit
    ht: dict[str, dict] = field(default_factory=dict)    # HT_* raw checks by name
    raw: list[dict] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return bool(self.fails)

    @property
    def ht_theme_qualified(self) -> bool | None:
        """True/False once all three HT checks are present; None = no HT
        checks returned or trio incomplete."""
        if set(self.ht) != HT_THEME_CHECKS:
            return None
        return all(c.get("result") != "WARNING" for c in self.ht.values())

    @property
    def quota_exhausted(self) -> bool:
        return (
            self.quota_used is not None
            and self.quota_limit is not None
            and self.quota_used >= self.quota_limit
        )

    def summary(self) -> str:
        parts = []
        for c in self.fails:
            limit, value = c.get("limit"), c.get("value")
            if limit is not None and value is not None:
                parts.append(f"{c.get('name')} FAIL ({value} vs limit {limit})")
            else:
                parts.append(f"{c.get('name')} FAIL")
        if not parts and self.pending:
            parts.append("pending: " + ",".join(self.pending))
        if self.quota_used is not None and self.quota_limit is not None:
            parts.append(f"quota {self.quota_used}/{self.quota_limit}")
        return "; ".join(parts) if parts else "all checks PASS"


def parse_checks(checks: list[dict] | None) -> PlatformCheckResult:
    """Classify a raw ``is.checks`` array into hard FAILs / pending / warnings."""
    out = PlatformCheckResult(raw=list(checks or []))
    for c in checks or []:
        name = c.get("name")
        result = c.get("result")
        if name == "REGULAR_SUBMISSION" and result != "PENDING":
            try:
                out.quota_used = int(c.get("value"))
                out.quota_limit = int(c.get("limit"))
            except (TypeError, ValueError):
                pass
        if name in HT_THEME_CHECKS:
            out.ht[name] = c
        if name in HARD_GATES:
            if result == "FAIL":
                out.fails.append(c)
            elif result == "PENDING":
                out.pending.append(name)
        elif name in SOFT_GATES and result == "WARNING":
            out.warnings.append(name)
    return out


def fetch_platform_checks(
    http_get,
    alpha_id: str,
    *,
    api_base: str = "https://api.worldquantbrain.com",
    retries: int = 6,
    max_wait: float = 30.0,
) -> PlatformCheckResult | None:
    """Fetch + parse the platform's submission checks for one alpha.

    ``http_get`` is any callable(url) -> requests.Response-like object, so both
    a raw ``requests.Session.get`` and ``RateLimitedClient.get`` plug in.

    Returns None = UNRESOLVED (caller policy: do NOT block on unresolved).

    /check computes lazily: a 200 with an empty body + Retry-After means "in
    flight". If it never resolves within the budget,
    falls back to the cached ``is.checks`` on GET /alphas/{id} — hard FAILs
    there (metric/ladder/sub-universe, computed at sim time) are still
    authoritative; only the async correlation checks stay PENDING.
    """
    check_url = f"{api_base}/alphas/{alpha_id}/check"
    for _ in range(retries):
        r = http_get(check_url)
        if r is None:
            return None  # rate-limited beyond caller's patience
        if r.status_code == 429:
            time.sleep(min(float(r.headers.get("Retry-After", 15)), max_wait))
            continue
        if r.status_code == 200 and not r.text.strip():
            time.sleep(min(float(r.headers.get("Retry-After", 5)), max_wait))
            continue
        if r.status_code == 200:
            try:
                payload = r.json()
            except ValueError:
                return None
            checks = (payload.get("is") or {}).get("checks")
            if checks:
                return parse_checks(checks)
        break  # non-retryable status or empty checks — fall through

    # Fallback: cached checks from the alpha record.
    r = http_get(f"{api_base}/alphas/{alpha_id}")
    if r is None or r.status_code != 200:
        return None
    try:
        payload = r.json()
    except ValueError:
        return None
    checks = (payload.get("is") or {}).get("checks")
    return parse_checks(checks) if checks else None


# ---------------------------------------------------------------------------
# Production-pool correlation
# ---------------------------------------------------------------------------

# Platform PROD_CORRELATION cutoff (same value as the self-correlation cutoff).
PROD_CORR_LIMIT = 0.70


def fetch_prodcorr(
    http_get,
    alpha_id: str,
    *,
    api_base: str = "https://api.worldquantbrain.com",
    retries: int = 16,
    wait: float = 15.0,
) -> float | None:
    """Resolve the alpha's max correlation vs the BRAIN production pool.

    ``GET /alphas/{id}/correlations/prod`` computes lazily: first calls
    return an empty 200 with Retry-After while the histogram warms. The
    resolved payload is ``{"records": [bucket rows], "max": ..., "min": ...}``;
    ``max`` is what the PROD_CORRELATION check compares against
    ``PROD_CORR_LIMIT``.

    Returns the max correlation, or None = UNRESOLVED. Unlike the /check
    pre-check, callers must treat UNRESOLVED as NOT submittable: a blind
    submit gambles the daily quota against a check the platform WILL enforce.
    """
    url = f"{api_base}/alphas/{alpha_id}/correlations/prod"
    for _ in range(retries):
        r = http_get(url)
        if r is None:
            time.sleep(wait)  # caller's rate limiter said back off
            continue
        if r.status_code == 429:
            time.sleep(max(wait, float(r.headers.get("Retry-After", wait))))
            continue
        if r.status_code == 200 and r.text.strip():
            try:
                payload = r.json()
            except ValueError:
                time.sleep(wait)
                continue
            mx = payload.get("max")
            if mx is not None:
                try:
                    return float(mx)
                except (TypeError, ValueError):
                    return None
            # body without max: records may be empty while compute finishes
        time.sleep(wait)
    return None
