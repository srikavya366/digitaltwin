"""Thin compatibility layer so the engine runs on PuLP 2.x or 4.x.

PuLP 4 moved variable creation onto the problem object and changed how the
solver status and the constraint list come back. Most machines still have
PuLP 2.x, so the engine talks to this module instead of to PuLP directly.
"""
import pulp

NEW_API = hasattr(pulp.LpProblem, 'add_variable')


def problem(name):
    return pulp.LpProblem(name, pulp.LpMaximize)


def var(p, name, lo=0, hi=None):
    if NEW_API:
        return p.add_variable(name, lo, hi)
    return pulp.LpVariable(name, lowBound=lo, upBound=hi)


def var_dict(p, name, indices, lo=0, hi=None):
    if NEW_API:
        return p.add_variable_dict(name, list(indices), lo, hi)
    return {i: pulp.LpVariable(f'{name}_{i}', lowBound=lo, upBound=hi) for i in indices}


def solver():
    """Prefer HiGHS, fall back to whatever CBC build is installed."""
    for maker in (lambda: pulp.HiGHS(msg=False),
                  lambda: pulp.HiGHS_CMD(msg=False),
                  lambda: pulp.PULP_CBC_CMD(msg=False),
                  lambda: pulp.COIN_CMD(msg=False)):
        try:
            s = maker()
            if s.available():
                return s
        except Exception:
            continue
    raise RuntimeError(
        'No linear solver found. Install one with:  pip install highspy')


def solve(p):
    """Returns True when an optimal solution was found."""
    out = p.solve(solver())
    status = getattr(out, 'status', out)
    if NEW_API:
        return status == 1
    return p.status == pulp.LpStatusOptimal


def duals(p):
    cons = p.constraints() if callable(getattr(p, 'constraints', None)) else p.constraints
    items = cons if isinstance(cons, (list, tuple)) else cons.values()
    return {c.name: (c.pi if c.pi is not None else 0.0) for c in items}


def value(x):
    v = pulp.value(x)
    return 0.0 if v is None else v


lpSum = pulp.lpSum
