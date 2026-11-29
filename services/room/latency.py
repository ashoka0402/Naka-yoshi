"""Distribution summaries for measured observations; no invented sample values."""

import math


def summarize_ms(values):
    if not values:
        return {"n": 0, "p50": None, "p95": None, "p99": None}
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("invalid_latency")
    ordered = sorted(values)

    def percentile(p):
        return round(ordered[max(0, math.ceil(len(ordered) * p) - 1)], 2)

    return {
        "n": len(ordered), "p50": percentile(0.5),
        "p95": percentile(0.95), "p99": percentile(0.99),
    }
