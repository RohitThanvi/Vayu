"""session.py - remembers a resolved plan (steps + the boundaries that were resolved) for a short time, so /agent/run runs exactly what the person was shown and never trusts geometry sent back by the browser."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional

from .area import Area
from .planner import Step

PLAN_TTL_S = 30 * 60
MAX_PLANS = 200


@dataclass
class StoredPlan:
    plan_id: str
    client: str
    created: float
    steps: List[Step]
    areas: Dict[str, Area]


class PlanStore:
    def __init__(self):
        self.plans: Dict[str, StoredPlan] = {}

    def put(self, client: str, steps: List[Step], areas: Dict[str, Area], now: Optional[float] = None) -> StoredPlan:
        now = time.time() if now is None else now
        for pid in [p for p, sp in self.plans.items() if now - sp.created > PLAN_TTL_S]:
            self.plans.pop(pid, None)
        while len(self.plans) >= MAX_PLANS:
            self.plans.pop(next(iter(self.plans)))
        sp = StoredPlan(uuid.uuid4().hex[:16], client, now, steps, areas)
        self.plans[sp.plan_id] = sp
        return sp

    def get(self, plan_id: str, client: str, now: Optional[float] = None) -> Optional[StoredPlan]:
        now = time.time() if now is None else now
        sp = self.plans.get(plan_id)
        if not sp or now - sp.created > PLAN_TTL_S or sp.client != client:
            return None
        return sp


PLANS = PlanStore()
