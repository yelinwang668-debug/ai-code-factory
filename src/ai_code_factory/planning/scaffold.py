"""Deterministic scaffolding; this module intentionally launches nothing."""

from __future__ import annotations

from datetime import datetime, timezone
import re

from .models import Plan, Task
from .validation import validate_plan


def _identifier(request: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", request.lower())
    return "-".join(words[:8]) or "fast-plan"


def scaffold_fast_plan(
    request: str,
    base_commit: str,
    *,
    plan_id: str | None = None,
    created_at: str | None = None,
) -> Plan:
    """Create a deterministic one-task plan, except for an optional timestamp."""

    identifier = plan_id or _identifier(request)
    timestamp = created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    plan = Plan(
        plan_id=identifier,
        request=request,
        mode="fast",
        base_commit=base_commit,
        tasks=[
            Task(
                id=identifier,
                title=request,
                instructions=request,
            )
        ],
        created_at=timestamp,
    )
    return validate_plan(plan)


create_fast_plan = scaffold_fast_plan
