"""Generative layer. Sits on top of agent.py and never replaces the engine.

The boundary, which is also the answer to "where is the AI?":

    the model reads words and writes words.
    the engine owns every number.

Two guarantees enforced in code, not by prompt wording:
  * parse_alert returns the same dictionary shape the deterministic parser does,
    validated field by field before the engine ever sees it.
  * narrate() refuses any reply containing a large number the engine did not
    produce, and falls back to the template instead.
"""
import re

import agent
import config as C
import llm

COMPONENTS = list(C.COMPONENTS)
KINDS = ('shipment_delay', 'capacity_cut', 'material_shortage')

SYSTEM_PARSE = (
    'You read supply chain disruption alerts and return structured JSON. '
    'You never invent details. If the alert does not state a value, omit the field. '
    'Reply with JSON only.'
)

SCHEMA_PARSE = {
    'type': 'object',
    'properties': {
        'kind': {'type': 'string', 'enum': list(KINDS)},
        'from_day': {'type': 'integer'}, 'to_day': {'type': 'integer'},
        'start': {'type': 'integer'}, 'end': {'type': 'integer'},
        'day': {'type': 'integer'},
        'component': {'type': 'string', 'enum': COMPONENTS},
        'severity': {'type': 'number'},
        'reading': {'type': 'string'},
    },
    'required': ['kind', 'reading'],
}


def _clamp_day(v, lo=C.FIRST, hi=C.LAST + 20):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except Exception:
        return None


def parse_alert(text, prefer_llm=True):
    """Free text -> scenario dict. Falls back to the regex parser on any doubt.

    Returns (scenario, source) where source is 'model', 'rules' or 'none'.
    """
    rules = agent.parse_alert(text)
    if not (prefer_llm and text and llm.available()):
        return rules, ('rules' if rules else 'none')

    prompt = (
        f'Planning horizon is day {C.FIRST} to day {C.LAST}. '
        f'Components are {", ".join(COMPONENTS)}.\n\n'
        'Classify this alert as exactly one of:\n'
        '  shipment_delay   - a shipment is late. Give from_day (originally due) '
        'and to_day (now arriving).\n'
        '  capacity_cut     - the plant loses output. Give start, end, and severity '
        'as a fraction from 0 to 1.\n'
        '  material_shortage- a receipt arrives short or is rejected. Give day, '
        'component, and severity as a fraction from 0 to 1.\n\n'
        'Also give "reading": one short sentence restating what you understood.\n\n'
        f'ALERT:\n{text}'
    )
    data = llm.complete_json(prompt, system=SYSTEM_PARSE, schema=SCHEMA_PARSE,
                             required=('kind',))
    if not data or data.get('kind') not in KINDS:
        return rules, ('rules' if rules else 'none')

    kind = data['kind']
    out = {'kind': kind}
    try:
        if kind == 'shipment_delay':
            frm = _clamp_day(data.get('from_day'))
            to = _clamp_day(data.get('to_day'))
            if frm is None or to is None or to <= frm:
                return rules, ('rules' if rules else 'none')
            out.update(from_day=frm, to_day=to,
                       reading=f'shipment due day {frm} now arriving day {to}')
        elif kind == 'capacity_cut':
            start = _clamp_day(data.get('start'), C.FIRST, C.LAST)
            end = _clamp_day(data.get('end'), C.FIRST, C.LAST)
            sev = float(data.get('severity') or 0)
            if start is None or end is None or end < start or not 0 < sev <= 1:
                return rules, ('rules' if rules else 'none')
            out.update(start=start, end=end, severity=sev,
                       reading=f'capacity down {int(sev*100)}% on days {start} to {end}')
        else:
            day = _clamp_day(data.get('day'), C.FIRST, C.LAST)
            comp = data.get('component')
            sev = float(data.get('severity') or 0)
            if day is None or comp not in COMPONENTS or not 0 < sev <= 1:
                return rules, ('rules' if rules else 'none')
            out.update(day=day, component=comp, severity=sev,
                       reading=f'{comp} receipt on day {day} down {int(sev*100)}%')
    except Exception:
        return rules, ('rules' if rules else 'none')
    return out, 'model'


# ------------------------------------------------------------ number guard
_NUM = re.compile(r'-?\d[\d,]*\.?\d*')
GUARD_FLOOR = 1000          # below this, numbers are days, counts and percentages


def _numbers(text):
    out = []
    for m in _NUM.findall(text or ''):
        try:
            out.append(abs(float(m.replace(',', ''))))
        except Exception:
            pass
    return out


def allowed_set(facts):
    """Every number the engine produced, plus the roundings a writer would use."""
    ok = set()
    def add(v):
        try:
            v = abs(float(v))
        except Exception:
            return
        ok.update({round(v, 2), round(v), round(v, -2), round(v, -3)})
        ok.add(round(v / 1000))              # "1.4 million" style
        ok.add(round(v / 100000, 1))
    def walk(x):
        if isinstance(x, dict):
            for v in x.values(): walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x: walk(v)
        elif isinstance(x, (int, float)):
            add(x)
    walk(facts)
    return ok


def check_numbers(text, facts, tol=0.02):
    """Return the first number in text the engine did not produce, or None."""
    ok = allowed_set(facts)
    for n in _numbers(text):
        if n < GUARD_FLOOR:
            continue
        if any(abs(n - a) <= max(tol * max(a, 1), 1) for a in ok):
            continue
        return n
    return None


SYSTEM_NARRATE = (
    'You are a supply chain planning assistant. You are given facts computed by an '
    'optimisation engine. Use ONLY those numbers. Never calculate, estimate or invent '
    'a figure. Write plainly for a planner, in British English, no bullet points '
    'unless asked, no headings, under 120 words.'
)


def narrate(facts, instruction, fallback):
    """Prose from engine facts. Returns (text, source).

    Any reply quoting a number the engine did not produce is discarded.
    """
    if not llm.available():
        return fallback, 'template'
    import json as _json
    prompt = (f'{instruction}\n\nFACTS (the only numbers you may use):\n'
              f'{_json.dumps(facts, indent=1, default=str)}')
    text = llm.complete(prompt, system=SYSTEM_NARRATE)
    if not text:
        return fallback, 'template'
    bad = check_numbers(text, facts)
    if bad is not None:
        return fallback, f'template (model quoted {bad:,.0f}, which the engine did not produce)'
    return text.strip(), 'model'
