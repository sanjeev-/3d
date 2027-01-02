"""Modal's refusal when its workspace has reached its spend limit, shared by the backend (a job that couldn't start,
jobs.budget.modal_refusing) and the workers (a fix-rounds run whose renders are refused, dolly_worker.rounds).

Modal doesn't document the wording, so any mention of a spend, spending, billing or budget limit (or cap) counts.
"""
from __future__ import annotations

import re

SPEND_LIMIT = re.compile(r"\b(spend|spending|billing|budget)\W+(limit|cap)", re.I)


def is_spend_limit(err) -> bool:
    """An error (or its text) saying Modal is over its spend limit."""
    return bool(SPEND_LIMIT.search(str(err or "")))
