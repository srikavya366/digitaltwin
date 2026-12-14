"""A generic multi-echelon supply network twin.

Nothing about the network is hardcoded. Nodes, materials, the bill of
materials, lanes, production, inventory, receipts, demand and recovery
options all come from a workbook, so the same code runs any company's
network at any size.

The time-phased linear program is built from whatever those tables contain.
"""
import os, warnings
warnings.filterwarnings('ignore')
import openpyxl
import lp
import kpis

SHEETS = ['Settings', 'Nodes', 'Materials', 'BOM', 'Lanes', 'Production',
          'Opening inventory', 'Scheduled receipts', 'Demand', 'Recovery options']


# ------------------------------------------------------------- reading
def _rows(wb, name):
    if name not in wb.sheetnames:
        return []
    ws = wb[name]
    raw = list(ws.iter_rows(values_only=True))
    # the header is the first row carrying two or more filled cells; anything
    # above it is a note for the reader
    start = None
    for i, r in enumerate(raw):
        if sum(1 for v in r if v is not None and str(v).strip() != '') >= 2:
            start = i
            break
    if start is None:
        return []
    hdr = [str(h).strip() if h is not None else '' for h in raw[start]]
    it = iter(raw[start + 1:])
    out = []
    for r in it:
        if all(v is None or str(v).strip() == '' for v in r):
            continue
        out.append({hdr[i]: r[i] for i in range(min(len(hdr), len(r)))})
    return out


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _i(v, d=0):
    return int(round(_f(v, d)))


def _s(v, d=''):
    return str(v).strip() if v is not None else d


def read_network(src):
    """Load a network workbook into a plain dict. Raises ValueError on bad data."""
    wb = openpyxl.load_workbook(src, data_only=True)
    missing = [s for s in ('Nodes', 'Materials', 'Lanes', 'Demand') if s not in wb.sheetnames]
    if missing:
        raise ValueError('workbook is missing required sheets: ' + ', '.join(missing))

    settings = {}
    for r in _rows(wb, 'Settings'):
        settings[_s(r.get('Setting'))] = r.get('Value')

    net = dict(
        first=_i(settings.get('Horizon first day'), 1),
        last=_i(settings.get('Horizon last day'), 14),
        escalation=_f(settings.get('Escalation penalty per unit'), 50000.0),
        currency=_s(settings.get('Currency'), 'USD'),
        carry_days=_f(settings.get('Carry-over days after horizon'), 0.0),
        nodes={}, materials={}, bom=[], lanes={}, production=[],
        opening=[], receipts=[], demand=[], options=[],
    )

    for r in _rows(wb, 'Nodes'):
        nid = _s(r.get('Node id'))
        if nid:
            net['nodes'][nid] = dict(name=_s(r.get('Name'), nid),
                                     type=_s(r.get('Type'), 'node').lower())
    for r in _rows(wb, 'Materials'):
        mid = _s(r.get('Material id'))
        if mid:
            net['materials'][mid] = dict(name=_s(r.get('Name'), mid))

    for r in _rows(wb, 'BOM'):
        out_m, in_m = _s(r.get('Output material')), _s(r.get('Input material'))
        if out_m and in_m:
            net['bom'].append(dict(node=_s(r.get('Node'), '*'), out=out_m,
                                   inp=in_m, qty=_f(r.get('Quantity per unit'), 1.0)))

    for r in _rows(wb, 'Lanes'):
        lid = _s(r.get('Lane id'))
        if not lid:
            continue
        net['lanes'][lid] = dict(
            frm=_s(r.get('From node')), to=_s(r.get('To node')),
            material=_s(r.get('Material'), '*'),
            lead=_i(r.get('Lead days'), 0),
            cap=_f(r.get('Capacity per day'), float('inf')) or float('inf'),
            cost=_f(r.get('Cost per unit'), 0.0),
            enabled=_i(r.get('Enabled'), 1) == 1)

    for r in _rows(wb, 'Production'):
        n, m = _s(r.get('Node')), _s(r.get('Material'))
        if n and m:
            net['production'].append(dict(node=n, material=m,
                                          cap=_f(r.get('Capacity per day'), 0.0),
                                          cost=_f(r.get('Cost per unit'), 0.0)))

    for r in _rows(wb, 'Opening inventory'):
        n, m = _s(r.get('Node')), _s(r.get('Material'))
        if n and m:
            net['opening'].append(dict(node=n, material=m, qty=_f(r.get('Quantity'))))

    for r in _rows(wb, 'Scheduled receipts'):
        n, m = _s(r.get('Node')), _s(r.get('Material'))
        if n and m:
            net['receipts'].append(dict(node=n, material=m, day=_i(r.get('Day')),
                                        qty=_f(r.get('Quantity'))))

    for r in _rows(wb, 'Demand'):
        c, m = _s(r.get('Customer node')), _s(r.get('Material'))
        if not (c and m):
            continue
        net['demand'].append(dict(
            customer=c, material=m, day=_i(r.get('Day')), qty=_f(r.get('Quantity')),
            tier=_i(r.get('Tier'), 4), price=_f(r.get('Price per unit')),
            vcost=_f(r.get('Variable cost per unit')),
            penalty=_f(r.get('Penalty per unit per day')),
            lost_share=min(1.0, max(0.0, _f(r.get('Lost share if unmet at end'), 0.0))),
            weight=_f(r.get('Strategic weight per unit'), 0.0)))

    for r in _rows(wb, 'Recovery options'):
        oid = _s(r.get('Option id'))
        if not oid:
            continue
        net['options'].append(dict(
            id=oid, label=_s(r.get('Label'), oid),
            group=_s(r.get('Group'), '') or oid,
            kind=_s(r.get('Type'), 'extra_supply').lower(),
            node=_s(r.get('Target node')), material=_s(r.get('Target material')),
            max_qty=_f(r.get('Maximum quantity'), 0.0),
            lead=_i(r.get('Lead days'), 0),
            cost=_f(r.get('Cost per unit'), 0.0),
            enabled=_i(r.get('Enabled'), 1) == 1,
            qualified=_i(r.get('Qualified'), 1) == 1))

    validate(net)
    return net


def validate(net):
    """Catch the mistakes people actually make, with a readable message."""
    problems = []
    for lid, l in net['lanes'].items():
        for end, key in (('From node', 'frm'), ('To node', 'to')):
            if l[key] not in net['nodes']:
                problems.append(f"Lane {lid}: {end} '{l[key]}' is not in Nodes")
        if l['material'] != '*' and l['material'] not in net['materials']:
            problems.append(f"Lane {lid}: material '{l['material']}' is not in Materials")
    for b in net['bom']:
        for k, lab in (('out', 'Output material'), ('inp', 'Input material')):
            if b[k] not in net['materials']:
                problems.append(f"BOM: {lab} '{b[k]}' is not in Materials")
    for p in net['production']:
        if p['node'] not in net['nodes']:
            problems.append(f"Production: node '{p['node']}' is not in Nodes")
    for d in net['demand']:
        if d['customer'] not in net['nodes']:
            problems.append(f"Demand: customer '{d['customer']}' is not in Nodes")
        if d['material'] not in net['materials']:
            problems.append(f"Demand: material '{d['material']}' is not in Materials")
    for o in net['options']:
        if o['node'] and o['node'] not in net['nodes']:
            problems.append(f"Recovery option {o['id']}: node '{o['node']}' is not in Nodes")
    if net['last'] < net['first']:
        problems.append('Settings: horizon last day is before the first day')
    if not net['demand']:
        problems.append('Demand sheet is empty: there is nothing to plan for')
    if problems:
        raise ValueError('; '.join(problems[:12]))
    return True


# --------------------------------------------------------------- solving
def solve(net, use_options=None, label='plan'):
    days = list(range(net['first'], net['last'] + 1))
    nodes, mats = net['nodes'], net['materials']
    lanes = {k: v for k, v in net['lanes'].items() if v['enabled']}
    opts = [o for o in net['options']
            if o['enabled'] and o['qualified']
            and (use_options is None or o['id'] in use_options)]

    p = lp.problem(f'net_{label}'.replace(' ', '_'))
    names = {}          # constraint name -> plain words, for the binding report
    pairs = [(n, m) for n in nodes for m in mats]

    inv = {(n, m): lp.var_dict(p, f'inv_{n}_{m}', days, 0, None) for n, m in pairs}
    flow = {(lid, m): lp.var_dict(p, f'f_{lid}_{m}', days, 0, None)
            for lid, l in lanes.items()
            for m in ([l['material']] if l['material'] != '*' else list(mats))}
    prod = {(pr['node'], pr['material']): lp.var_dict(
        p, f"prd_{pr['node']}_{pr['material']}", days, 0, None) for pr in net['production']}
    ovt = {(pr['node'], pr['material']): lp.var_dict(
        p, f"ot_{pr['node']}_{pr['material']}", days, 0, 0) for pr in net['production']}

    dem_keys = sorted({(d['customer'], d['material']) for d in net['demand']})
    dmap = {}
    for d in net['demand']:
        dmap[(d['customer'], d['material'], d['day'])] = \
            dmap.get((d['customer'], d['material'], d['day']), 0.0) + d['qty']
    terms = {}
    for d in net['demand']:
        k = (d['customer'], d['material'])
        if k not in terms:
            terms[k] = dict(tier=d['tier'], price=d['price'],
                            vcost=d['vcost'], penalty=d['penalty'],
                            lost_share=d.get('lost_share', 0.0),
                            weight=d.get('weight', 0.0))
        else:
            terms[k]['tier'] = min(terms[k]['tier'], d['tier'])

    deliver = {k: lp.var_dict(p, f'del_{k[0]}_{k[1]}', days, 0, None) for k in dem_keys}
    backlog = {k: lp.var_dict(p, f'bl_{k[0]}_{k[1]}', days, 0, None) for k in dem_keys}

    ovar, oarr = {}, {}
    for o in opts:
        if o['kind'] == 'overtime':
            key = (o['node'], o['material'])
            if key in ovt:
                ovt[key] = lp.var_dict(p, f"ot_{o['node']}_{o['material']}_{o['id']}",
                                       days, 0, o['max_qty'])
                ovar[o['id']] = ovt[key]
        else:
            ovar[o['id']] = lp.var(p, f"opt_{o['id']}", 0, o['max_qty'])
            oarr[o['id']] = net['first'] + o['lead']

    opening = {}
    for r in net['opening']:
        opening[(r['node'], r['material'])] = opening.get((r['node'], r['material']), 0.0) + r['qty']
    receipts = {}
    for r in net['receipts']:
        receipts[(r['node'], r['material'], r['day'])] = \
            receipts.get((r['node'], r['material'], r['day']), 0.0) + r['qty']

    # inventory balance at every node, every material, every day
    for n, m in pairs:
        for i, d in enumerate(days):
            prev = inv[(n, m)][days[i - 1]] if i else opening.get((n, m), 0.0)
            arrive = []
            for (lid, lm), fv in flow.items():
                l = lanes[lid]
                if l['to'] == n and lm == m:
                    src = i - l['lead']
                    if src >= 0:
                        arrive.append(fv[days[src]])
            depart = [fv[d] for (lid, lm), fv in flow.items()
                      if lanes[lid]['frm'] == n and lm == m]
            made = [prod[(n, m)][d]] if (n, m) in prod else []
            used = []
            for b in net['bom']:
                if b['inp'] == m and b['node'] in ('*', n) and (n, b['out']) in prod:
                    used.append(b['qty'] * prod[(n, b['out'])][d])
            extra = []
            for o in opts:
                if o['kind'] != 'overtime' and o['node'] == n and o['material'] == m \
                        and oarr[o['id']] == d:
                    extra.append(ovar[o['id']])
            sold = [deliver[(n, m)][d]] if (n, m) in deliver else []
            p += (inv[(n, m)][d] == prev + lp.lpSum(arrive) + lp.lpSum(made)
                  + receipts.get((n, m, d), 0.0) + lp.lpSum(extra)
                  - lp.lpSum(depart) - lp.lpSum(used) - lp.lpSum(sold),
                  f'bal_{n}_{m}_{d}')
            names[f'bal_{n}_{m}_{d}'] = (f'{n} stock of {m} on day {d}', 'bal', d)

    for pr in net['production']:
        key = (pr['node'], pr['material'])
        for d in days:
            p += (prod[key][d] <= pr['cap'] + ovt[key][d], f"cap_{key[0]}_{key[1]}_{d}")
            names[f"cap_{key[0]}_{key[1]}_{d}"] = (f'{key[0]} capacity for {key[1]} on day {d}', 'cap', d)

    for lid, l in lanes.items():
        if l['cap'] != float('inf'):
            for d in days:
                ms = [fv[d] for (ll, mm), fv in flow.items() if ll == lid]
                p += (lp.lpSum(ms) <= l['cap'], f'lane_{lid}_{d}')
                names[f'lane_{lid}_{d}'] = (f'lane {lid} on day {d}', 'lane', d)

    for k in dem_keys:
        for i, d in enumerate(days):
            prev = backlog[k][days[i - 1]] if i else 0
            p += (backlog[k][d] == prev + dmap.get((k[0], k[1], d), 0.0) - deliver[k][d],
                  f'dem_{k[0]}_{k[1]}_{d}')

    # tier-1 commitments: escalate, never relax quietly
    slack, hard = {}, {}
    for d in net['demand']:
        if d['tier'] == 1:
            k = (d['customer'], d['material'])
            hard[k] = hard.get(k, 0.0) + d['qty']
    for k, total in hard.items():
        slack[k] = lp.var(p, f'esc_{k[0]}_{k[1]}', 0, None)
        p += (lp.lpSum(deliver[k][d] for d in days) + slack[k] >= total,
              f'tier1_{k[0]}_{k[1]}')
        names[f'tier1_{k[0]}_{k[1]}'] = (f'tier-1 commitment to {k[0]}', 'tier1', None)

    contrib = lp.lpSum((terms[k]['price'] - terms[k]['vcost']) * deliver[k][d]
                       for k in dem_keys for d in days)
    delay = lp.lpSum(terms[k]['penalty'] * backlog[k][d] for k in dem_keys for d in days)
    lane_cost = lp.lpSum(lanes[lid]['cost'] * fv[d]
                         for (lid, mm), fv in flow.items() for d in days)
    prod_cost = lp.lpSum(pr['cost'] * prod[(pr['node'], pr['material'])][d]
                         for pr in net['production'] for d in days)
    opt_cost = []
    for o in opts:
        if o['kind'] == 'overtime':
            opt_cost.append(lp.lpSum(ovar[o['id']][d] * o['cost'] for d in days))
        else:
            opt_cost.append(ovar[o['id']] * o['cost'])
    esc = lp.lpSum(net['escalation'] * s for s in slack.values())
    carry = net.get('carry_days', 0.0)
    term_unit = {k: (terms[k]['lost_share'] * (terms[k]['price'] - terms[k]['vcost'])
                     + (1 - terms[k]['lost_share']) * terms[k]['penalty'] * carry)
                 for k in dem_keys}
    terminal = lp.lpSum(term_unit[k] * backlog[k][days[-1]] for k in dem_keys)
    # tier 3: governance weight; steers the plan, excluded from every money figure
    strategic = lp.lpSum(terms[k]['weight'] * deliver[k][d] for k in dem_keys for d in days)
    p += (contrib - delay - terminal - lane_cost - prod_cost - lp.lpSum(opt_cost) - esc
          + strategic)

    if not lp.solve(p):
        return dict(status='infeasible', label=label)

    duals = lp.duals(p)
    v = lambda x: round(lp.value(x), 6)

    delivered = {f'{k[0]}|{k[1]}': sum(v(deliver[k][d]) for d in days) for k in dem_keys}
    demanded = {f'{k[0]}|{k[1]}': sum(q for (c, m, _), q in dmap.items() if (c, m) == k)
                for k in dem_keys}
    chosen = {}
    for o in opts:
        chosen[o['id']] = (sum(v(ovar[o['id']][d]) for d in days)
                           if o['kind'] == 'overtime' else v(ovar[o['id']]))
    rec_cost = sum(chosen[o['id']] * o['cost'] for o in opts)
    contribution = sum((terms[k]['price'] - terms[k]['vcost'])
                       * delivered[f'{k[0]}|{k[1]}'] for k in dem_keys)
    delay_cost = sum(terms[k]['penalty'] * v(backlog[k][d]) for k in dem_keys for d in days)
    terminal_cost = sum(term_unit[k] * v(backlog[k][days[-1]]) for k in dem_keys)
    other_cost = (sum(lanes[lid]['cost'] * v(fv[d]) for (lid, mm), fv in flow.items() for d in days)
                  + sum(pr['cost'] * v(prod[(pr['node'], pr['material'])][d])
                        for pr in net['production'] for d in days))
    risk = {f'{k[0]}|{k[1]}': kpis.segment_risk(
        {d: dmap.get((k[0], k[1], d), 0.0) for d in days},
        {d: v(deliver[k][d]) for d in days}, days,
        terms[k]['price'], terms[k]['price'] - terms[k]['vcost'], terms[k]['lost_share'])
        for k in dem_keys}
    cap_days = sorted({names[c][2] for c, pi in duals.items()
                       if c in names and names[c][1] == 'cap' and abs(pi) > 1e-6})

    rows = []
    for d in days:
        row = dict(day=d)
        for (n, m), pv in prod.items():
            row[f'make {n} {m}'] = v(pv[d])
        for k in dem_keys:
            row[f'deliver {k[0]}'] = v(deliver[k][d])
            row[f'backlog {k[0]}'] = v(backlog[k][d])
        rows.append(row)

    return dict(
        status='optimal', label=label, days=days, rows=rows,
        delivered=delivered, demanded=demanded,
        delivered_total=round(sum(delivered.values()), 2),
        demanded_total=round(sum(demanded.values()), 2),
        backlog_end={f'{k[0]}|{k[1]}': v(backlog[k][days[-1]]) for k in dem_keys},
        options=chosen,
        option_labels={o['id']: o['label'] for o in opts},
        option_groups={o['id']: o['group'] for o in opts},
        recovery_cost=round(rec_cost, 2),
        contribution=round(contribution, 2),
        delay_cost=round(delay_cost, 2),
        terminal_cost=round(terminal_cost, 2),
        other_cost=round(other_cost, 2),
        net=round(contribution - delay_cost - terminal_cost - other_cost - rec_cost, 2),
        risk=risk, risk_total=kpis.total(risk),
        capacity_binding_days=cap_days,
        constraint_names=names,
        deliver_by_day={f'{k[0]}|{k[1]}': {d: v(deliver[k][d]) for d in days} for k in dem_keys},
        inventory_close={f'{n}|{m}': v(inv[(n, m)][days[-1]]) for n, m in pairs},
        produced={f'{n}|{m}': sum(v(pv[d]) for d in days) for (n, m), pv in prod.items()},
        escalation={f'{k[0]}|{k[1]}': v(s) for k, s in slack.items()},
        hard_commitments={f'{k[0]}|{k[1]}': q for k, q in hard.items()},
        objective=round(lp.value(p.objective), 2),
        duals=duals,
    )


def binding(result, top=4):
    """The constraints with the largest shadow prices, in plain words."""
    names = result.get('constraint_names', {})
    items = [(k, val) for k, val in result.get('duals', {}).items() if abs(val) > 1e-6]
    items.sort(key=lambda kv: -abs(kv[1]))
    out = []
    for name, pi in items[:top]:
        if name in names:
            text, kind, _ = names[name]
            out.append(text if kind == 'tier1' else f'{text} ({pi:,.0f}/unit)')
    return '; '.join(out) if out else 'none'
