"""FR-001: cost ledger for the self-evolving loop PRD.

* Hard cap for this PRD: $150 (plan <= $130, reserve $20). The repository-wide
  cap ($500, CLAUDE.md) is reported alongside.
* A step is approved with an expected cost E; its cap is 1.5 x E. Every paid
  call first reserves its worst case (prompt-byte bound + output limit at the
  model price, times attempts). A reservation that would push the step past
  1.5 x E, or the PRD past $150, is refused and the step stops.
* Actual usage replaces the reservation; unknown usage keeps the reservation.
* Calls and tokens are counted per model so results can report "LLM calls and
  tokens per 10k paragraphs" (FR-001, r7d). A call is one settled request; a
  reservation may cover several attempts (``attempts``) but settles once.
* One paid process at a time (file lock held for the process life).

The machine ledger is JSON Lines; ``render_markdown`` writes the human table
for ``docs/ledger-2026Q4.md``.
"""

from __future__ import annotations

import fcntl
import json
import threading
import time
from pathlib import Path
from typing import Any

PRD_HARD_CAP_USD = 150.0
PRD_PLAN_CAP_USD = 130.0
PRD_RESERVE_USD = 20.0
REPO_HARD_CAP_USD = 500.0
STEP_CAP_FACTOR = 1.5

# USD per 1M tokens (input, output), standard tier.
# gpt-6-luna: data/2wiki/build-20261007-extract-gpt-6-luna/manifest.json.
# gpt-5.4 sync: pilot/validator-v3/v3n_team_decide.py (SYNC_IN, SYNC_OUT).
PRICES: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-5.4-2026-03-05": (2.50, 15.00),
    "gpt-4.1-mini": (0.40, 1.60),  # src/run_2wiki_extract.py PRICES; FR-002 statedness judge candidate
    # Provider model page, checked 2026-11-28 (PRG-12: HippoRAG 2 OpenIE over the 2Wiki passages).
    "gpt-4o-mini-2024-07-18": (0.15, 0.60),
    # Embeddings have no output tokens. Same rate as the 2026-10-27 h2-embed-* ledger rows
    # (tools/hipporag2/run_h2_t6.py, HopMend prereg addendum 9-1).
    "text-embedding-3-large": (0.13, 0.0),
}
# OpenAI Batch API is billed at half the synchronous price. This factor is not
# re-checked against the price page in this commit; check it before the first
# Batch submission and record the page date in the ledger note.
BATCH_FACTOR = 0.5
BATCH_PRICE_VERIFIED = False


def usd(model: str, input_tokens: int, output_tokens: int, *, batch: bool = False) -> float:
    if model not in PRICES:
        raise KeyError(f"no price for model {model}")
    price_in, price_out = PRICES[model]
    factor = BATCH_FACTOR if batch else 1.0
    return (input_tokens / 1e6 * price_in + output_tokens / 1e6 * price_out) * factor


def message_token_bound(messages: list[dict[str, str]]) -> int:
    """A BPE token covers at least one UTF-8 byte; +64 for message framing."""
    return sum(len(m["content"].encode("utf-8")) for m in messages) + 64


class CapExceeded(Exception):
    pass


def start_allowed(ledger_path: Path, expected_usd: float, *, prd_cap_usd: float = PRD_HARD_CAP_USD,
                  plan_cap_usd: float = PRD_PLAN_CAP_USD) -> dict[str, Any]:
    """FR-001 start gate: a step starts only if expected x 1.5 fits the remaining hard cap.
    A step that would push planned spend past the plan cap ($130) is flagged (uses the reserve)."""
    prior = 0.0
    if Path(ledger_path).exists():
        prior = sum(json.loads(l)["usd"] for l in Path(ledger_path).read_text().splitlines() if l.strip())
    need = expected_usd * STEP_CAP_FACTOR
    return {"allowed": prior + need <= prd_cap_usd, "prior_usd": round(prior, 6), "step_cap_usd": round(need, 6),
            "remaining_usd": round(prd_cap_usd - prior, 6), "uses_reserve": prior + expected_usd > plan_cap_usd}


class Ledger:
    def __init__(self, path: Path, *, step: str, expected_usd: float, prd_cap_usd: float = PRD_HARD_CAP_USD,
                 repo_prior_usd: float = 0.0):
        if expected_usd < 0:
            raise ValueError("expected_usd must be >= 0")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_handle = open(self.path.with_suffix(".lock"), "w")
        try:
            fcntl.flock(self._lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._lock_handle.close()
            raise SystemExit(f"another paid process holds {self.path.with_suffix('.lock')}") from exc
        self.step = step
        self.expected = expected_usd
        self.step_cap = round(expected_usd * STEP_CAP_FACTOR, 8)
        self.prd_cap = prd_cap_usd
        self.repo_prior = repo_prior_usd
        self.prior = self.total_recorded()
        self.committed = 0.0
        self.reserved = 0.0
        self.refused = 0
        self.stopped = False
        self.by_model: dict[str, dict[str, int]] = {}
        self.unknown_usage_calls = 0
        self.lock = threading.Lock()

    def total_recorded(self) -> float:
        if not self.path.exists():
            return 0.0
        return sum(json.loads(line)["usd"] for line in self.path.read_text().splitlines() if line.strip())

    def reserve(self, model: str, input_bound: int, max_output_tokens: int, *, attempts: int = 1,
                batch: bool = False) -> float | None:
        if batch and not BATCH_PRICE_VERIFIED:
            raise CapExceeded("Batch price factor is not verified; check the price page and set BATCH_PRICE_VERIFIED")
        amount = attempts * usd(model, input_bound, max_output_tokens, batch=batch)
        with self.lock:
            if self.stopped:
                self.refused += 1
                return None
            step_total = self.committed + self.reserved + amount
            if step_total > self.step_cap or self.prior + step_total > self.prd_cap:
                self.refused += 1
                if not self.stopped:
                    self.stopped = True  # 1.5x rule: the step stops at the first refusal
                    self._stop_row("STEP_CAP" if step_total > self.step_cap else "PRD_CAP", amount)
                return None
            self.reserved += amount
            return amount

    def settle(self, model: str, amount: float, usage: Any | None, *, batch: bool = False, note: str = "") -> float:
        """usage: object with prompt_tokens/completion_tokens, or None (unknown: keep reservation)."""
        if usage is not None:
            tin = int(getattr(usage, "prompt_tokens", 0) or 0)
            tout = int(getattr(usage, "completion_tokens", 0) or 0)
            actual = usd(model, tin, tout, batch=batch)
        else:
            tin = tout = None
            actual = amount
        row = {"ts": round(time.time(), 3), "step": self.step, "model": model, "batch": batch,
               "input_tokens": tin, "output_tokens": tout, "usd": round(actual, 8),
               "usage_known": usage is not None, "note": note}
        with self.lock:
            self.reserved -= amount
            self.committed += actual
            m = self.by_model.setdefault(model, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
            m["calls"] += 1
            if usage is None:
                self.unknown_usage_calls += 1
            else:
                m["input_tokens"] += tin
                m["output_tokens"] += tout
            if self.committed > self.step_cap:
                self.stopped = True
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        return actual

    def _stop_row(self, reason: str, refused_amount: float) -> None:
        """Ledger record of the stop (usd 0); the caller marks the step valid=false."""
        row = {"ts": round(time.time(), 3), "step": self.step, "model": None, "batch": False, "input_tokens": None,
               "output_tokens": None, "usd": 0.0, "usage_known": True,
               "note": f"STOPPED_BY_COST_CAP:{reason}; refused reservation {refused_amount:.6f}; "
                       f"committed {self.committed:.6f}; step cap {self.step_cap:.6f}"}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    def close(self) -> None:
        fcntl.flock(self._lock_handle, fcntl.LOCK_UN)
        self._lock_handle.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def summary(self, *, paragraphs: int | None = None) -> dict[str, Any]:
        calls = sum(m["calls"] for m in self.by_model.values())
        tokens_in = sum(m["input_tokens"] for m in self.by_model.values())
        tokens_out = sum(m["output_tokens"] for m in self.by_model.values())
        per_10k = None
        if paragraphs:  # undefined (None), not 0, when there are no paragraphs
            scale = 10_000 / paragraphs
            per_10k = {"calls": round(calls * scale, 2), "input_tokens": round(tokens_in * scale),
                       "output_tokens": round(tokens_out * scale)}
        return {
            "step": self.step,
            "expected_usd": self.expected,
            "step_cap_usd": self.step_cap,
            "prd_cap_usd": self.prd_cap,
            "prd_prior_usd": round(self.prior, 6),
            "step_cost_usd": round(self.committed, 6),
            "prd_total_after_usd": round(self.prior + self.committed, 6),
            "repo_total_after_usd": round(self.repo_prior + self.prior + self.committed, 6),
            "repo_cap_usd": REPO_HARD_CAP_USD,
            "stopped_by_cost_cap": self.stopped,
            "valid": not self.stopped,  # a step stopped by the cap is incomplete
            "refused_reservations": self.refused,
            "calls_with_unknown_usage_charged_at_reservation": self.unknown_usage_calls,
            "by_model": {k: dict(v) for k, v in self.by_model.items()},
            "paragraphs": paragraphs,
            "per_10k_paragraphs": per_10k,
            "batch_price_verified": BATCH_PRICE_VERIFIED,
        }


def render_markdown(ledger_path: Path) -> str:
    """Per-step totals from the JSONL ledger, for docs/ledger-2026Q4.md."""
    rows = []
    if Path(ledger_path).exists():
        rows = [json.loads(l) for l in Path(ledger_path).read_text().splitlines() if l.strip()]
    steps: dict[str, dict[str, Any]] = {}
    for r in rows:
        s = steps.setdefault(r["step"], {"calls": 0, "usd": 0.0, "unknown": 0})
        if r.get("model") is None:
            continue  # stop markers
        s["calls"] += 1
        s["usd"] += r["usd"]
        s["unknown"] += 0 if r["usage_known"] else 1
    total = sum(s["usd"] for s in steps.values())
    lines = ["| 단계 | 호출 | 지출 (USD) | usage 미상 |", "|---|---|---|---|"]
    lines += [f"| {k} | {v['calls']} | {v['usd']:.4f} | {v['unknown']} |" for k, v in sorted(steps.items())]
    lines.append(f"| **합계** | {sum(v['calls'] for v in steps.values())} | **{total:.4f}** | |")
    return "\n".join(lines) + "\n"
