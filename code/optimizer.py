"""One variable per flexible placement (USD) or indivisible offer (0/1)."""
from dataclasses import dataclass
from fractions import Fraction
from math import floor
from scipy.optimize import linprog, milp, Bounds, LinearConstraint
import numpy as np


def passes(value, op, limit):
    if value is None:
        return None
    return {"<=": value <= limit, ">=": value >= limit}[op]


def project(count, spend, price):
    return floor(count * Fraction(str(price)) / Fraction(str(spend)))


def score(objective, count, spend, contribution=None, incentive=0):
    if objective == "cost_per_outcome":
        return spend / count if count else None
    if objective == "max_confirmed_outcomes":
        return count
    if objective == "net_value":
        return None if contribution is None else count * (contribution - incentive) - spend
    raise ValueError(objective)


@dataclass
class Offer:
    # Map (scope, ad) to dollars consumed per unit of the variable.
    costs: dict
    gain: float
    fixed: bool = False
    numerator: int = 0
    denominator: int = 0


def solve(offers, budget, caps, groups=(), exclusions=(), rate=None):
    """Maximize linear gain subject to placement, group and rollout constraints."""
    if not offers:
        return {}, []
    costs = [sum(o.costs.values()) for o in offers]
    rows, limits = [costs], [budget]
    for keys, cap in [*groups, *(([k], v) for k, v in caps.items())]:
        rows.append([sum(o.costs.get(k, 0) for k in keys) for o in offers])
        limits.append(cap)
    for indices in exclusions:
        rows.append([int(i in indices) for i in range(len(offers))])
        limits.append(1)
    if rate:
        op, pct = rate
        sign = {"<=": 1, ">=": -1}[op]
        rows.append([sign * (100 * o.numerator - pct * o.denominator) for o in offers])
        limits.append(0)
    c = [-o.gain for o in offers]
    integer = [int(o.fixed) for o in offers]
    upper = [1 if o.fixed else budget for o in offers]
    if any(integer):
        result = milp(c, integrality=integer, bounds=Bounds(0, upper),
                      constraints=LinearConstraint(rows, -np.inf, limits),
                      options={"mip_rel_gap": 0})
    else:
        result = linprog(c, A_ub=rows, b_ub=limits, bounds=[(0, u) for u in upper],
                         method="highs")
    if not result.success:
        raise RuntimeError(result.message)
    x = [round(v) if o.fixed else round(float(v), 2) for o, v in zip(offers, result.x)]
    if np.any(np.array(rows) @ x > np.array(limits) + 1e-7):
        raise ValueError("Rounded plan violates a constraint")
    allocation = {k: round(sum(v * o.costs.get(k, 0) for o, v in zip(offers, x)), 2)
                  for k in caps}
    return {k: v for k, v in allocation.items() if v > 0}, x
