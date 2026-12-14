"""Supply network digital twin - upload your own network and plan it.

    py -m streamlit run net_app.py
"""
import os, copy, warnings
warnings.filterwarnings('ignore')
import pandas as pd
import streamlit as st
import netmodel, net_template, auditlog, ui

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, 'network_template.xlsx')


# --------------------------------------------------------------- network
st.sidebar.title('Your network')
if not os.path.exists(TEMPLATE):
    net_template.write(TEMPLATE)
with open(TEMPLATE, 'rb') as fh:
    st.sidebar.download_button('Download the network template', fh.read(),
                               file_name='network_template.xlsx', width='stretch')

up = st.sidebar.file_uploader('Upload your network workbook', type=['xlsx'])
source = up if up is not None else TEMPLATE

try:
    net = netmodel.read_network(source)
except ValueError as exc:
    st.error('That workbook could not be used:')
    for line in str(exc).split('; '):
        st.write('- ' + line)
    st.info('Download the template, keep the sheet and column names, and try again.')
    st.stop()
except Exception as exc:
    st.error(f'Could not open that file: {exc}')
    st.stop()

CUR = net.get('currency') or ''
money = lambda x: f"{CUR} {x:,.0f}".strip()

origin = 'your uploaded network' if up is not None else 'the built-in example network'
st.sidebar.success(f"{len(net['nodes'])} nodes · {len(net['materials'])} materials · "
                   f"{len(net['lanes'])} lanes · {len(net['demand'])} demand rows")

# ------------------------------------------------------------- scenario
st.sidebar.divider()
st.sidebar.title('Disruption')
kind = st.sidebar.selectbox('What has gone wrong?',
                            ['Nothing', 'Delay a scheduled receipt',
                             'Cut a scheduled receipt', 'Cut production capacity',
                             'Slow down a lane', 'Close a lane'])

work = copy.deepcopy(net)
label = 'No disruption'

if kind == 'Delay a scheduled receipt' and net['receipts']:
    days = sorted({r['day'] for r in net['receipts']})
    day = st.sidebar.selectbox('Receipts due on day', days)
    to = st.sidebar.number_input('Now arriving on day', int(day), int(day) + 60, int(day) + 6)
    for r in work['receipts']:
        if r['day'] == day:
            r['day'] = int(to)
    label = f'Receipts due day {day} now arrive day {int(to)}'

elif kind == 'Cut a scheduled receipt' and net['receipts']:
    days = sorted({r['day'] for r in net['receipts']})
    day = st.sidebar.selectbox('Receipts due on day', days)
    mats = sorted({r['material'] for r in net['receipts'] if r['day'] == day})
    mat = st.sidebar.selectbox('Material', ['All'] + mats)
    sev = st.sidebar.slider('Shortfall', 0.0, 1.0, 0.5, 0.05)
    for r in work['receipts']:
        if r['day'] == day and (mat == 'All' or r['material'] == mat):
            r['qty'] *= (1 - sev)
    label = f"{mat} receipts on day {day} cut {sev:.0%}"

elif kind == 'Cut production capacity' and net['production']:
    pn = st.sidebar.selectbox('Node', sorted({p['node'] for p in net['production']}))
    sev = st.sidebar.slider('Capacity lost', 0.0, 1.0, 0.3, 0.05)
    for p in work['production']:
        if p['node'] == pn:
            p['cap'] *= (1 - sev)
    label = f'{pn} capacity down {sev:.0%}'

elif kind in ('Slow down a lane', 'Close a lane') and net['lanes']:
    lid = st.sidebar.selectbox('Lane', list(net['lanes']))
    if kind == 'Close a lane':
        work['lanes'][lid]['enabled'] = False
        label = f'Lane {lid} closed'
    else:
        cur = net['lanes'][lid]['lead']
        new = st.sidebar.number_input('New lead time, days', 0, 120, cur + 10)
        work['lanes'][lid]['lead'] = int(new)
        label = f'Lane {lid} lead time {cur} to {int(new)} days'

disrupted = label != 'No disruption'

# Options that share a Group (e.g. the three components of one air-freight kit)
# are switched on, and compared, together: one component alone builds nothing.
st.sidebar.divider()
st.sidebar.title('Recovery options')
available = [o for o in net['options'] if o['enabled'] and o['qualified']]
blocked = [o for o in net['options'] if o['enabled'] and not o['qualified']]
groups = {}
for o in available:
    groups.setdefault(o['group'], []).append(o['id'])
chosen_groups = [g for g in groups
                 if st.sidebar.checkbox(g, True, key='grp_' + g,
                                        help=', '.join(o['label'] for o in available
                                                       if o['group'] == g))]
chosen_ids = [i for g in chosen_groups for i in groups[g]]
for o in blocked:
    st.sidebar.caption(f"{o['label']} - not qualified, so the model will not use it")

# ---------------------------------------------------------------- solve
with st.spinner('Solving the network...'):
    base = netmodel.solve(net, use_options=[], label='base')
    base_best = netmodel.solve(net, use_options=chosen_ids, label='base_best')
    dis = netmodel.solve(work, use_options=[], label='dis')
    rec = netmodel.solve(work, use_options=chosen_ids, label='rec')

if rec['status'] != 'optimal' or base['status'] != 'optimal' or dis['status'] != 'optimal':
    st.error('No feasible plan. Check capacities, lead times and the horizon.')
    st.stop()

st.title('Supply network digital twin')
st.caption(f'{label}  ·  days {net["first"]} to {net["last"]}  ·  running on {origin}'
           f'  ·  money in {CUR or "the workbook currency"}, figures illustrative')
if up is None:
    st.info('**Running on the built-in example network.** Download the template in the '
            'sidebar, replace the rows with your own nodes, lanes, materials and demand, '
            'and upload it. Nothing is hardcoded.')

c = st.columns(5)
c[0].metric('Delivered', f"{rec['delivered_total']:,.0f}",
            f"{rec['delivered_total'] - dis['delivered_total']:+,.0f} vs no action")
c[1].metric('Demanded', f"{rec['demanded_total']:,.0f}")
c[2].metric('Revenue at risk',
            ui.short_money(rec['risk_total']['revenue_at_risk'], CUR or 'USD'),
            help='Units not delivered on their due date, at price. Exposure, not loss. '
                 'Exactly ' + money(rec['risk_total']['revenue_at_risk']) + '.')
c[3].metric('Confirmed loss',
            ui.short_money(rec['risk_total']['revenue_lost'], CUR or 'USD'),
            help='Units still owed at the end that the customer will not wait for. '
                 'Exactly ' + money(rec['risk_total']['revenue_lost']) + '.')
c[4].metric('Net value', ui.short_money(rec['net'], CUR or 'USD'),
            help='Contribution less delay penalties, end-of-horizon cost and recovery cost. '
                 'Strategic weights are excluded. Exactly ' + money(rec['net']) + '.')

esc = {k: v for k, v in rec.get('escalation', {}).items() if v > 0.5}
if esc:
    st.error('Hard commitments that cannot be met, escalated rather than relaxed: '
             + ', '.join(f"{k.split('|')[0]} short by {v:,.0f}" for k, v in esc.items()))

tabs = st.tabs(['Recommendation', 'Options', 'Money at risk', 'Network', 'Plan',
                'Approval log'])

with tabs[0]:
    cover = base['delivered_total'] / max(base['demanded_total'], 1)
    st.write(f"- Before anything goes wrong the network covers **{cover:.0%}** of demand: "
             f"{base['delivered_total']:,.0f} of {base['demanded_total']:,.0f} units. "
             f"That structural shortfall is reported separately from any disruption.")
    lost = base['delivered_total'] - dis['delivered_total']
    if not disrupted:
        st.write('- No disruption applied.')
    elif lost > 0.5:
        st.write(f"- Without action this disruption costs **{lost:,.0f} units**: "
                 f"deliveries fall from {base['delivered_total']:,.0f} to "
                 f"{dis['delivered_total']:,.0f}.")
    else:
        st.write(f"- This disruption does not reduce volume inside the horizon, but it shifts "
                 f"timing: net value moves by **{money(dis['net'] - base['net'])}**.")
    used = {rec['option_labels'][k]: v for k, v in rec['options'].items() if v > 0.5}
    if used:
        st.write('- Recommended: ' + ', '.join(f'**{k}** {v:,.0f} units'
                                               for k, v in used.items())
                 + f" at a recovery cost of **{money(rec['recovery_cost'])}**, "
                   f"bringing delivery to {rec['delivered_total']:,.0f} units.")
    else:
        st.write('- No recovery option improves on doing nothing under these settings.')
    if disrupted:
        st.write(f"- After recovery the disruption still costs **{money(base_best['net'] - rec['net'])}** "
                 f"of net value against the best plan with no disruption and the same options. "
                 f"That is the figure attributable to this event.")
    st.write(f"- Binding constraint: **{netmodel.binding(rec, 3)}**")
    if rec['capacity_binding_days']:
        st.write(f"- Production capacity also binds on day(s) "
                 f"{', '.join(map(str, rec['capacity_binding_days']))}, so overtime can add value.")
    else:
        st.write('- Production capacity does not bind anywhere in this plan.')

    st.subheader('Delivery by customer')
    rows = [dict(Customer=k.split('|')[0], Material=k.split('|')[1],
                 Demanded=rec['demanded'][k], Delivered=round(v, 1),
                 Short=round(rec['demanded'][k] - v, 1),
                 **{'Fill rate': f"{v / rec['demanded'][k]:.0%}" if rec['demanded'][k] else '-'})
            for k, v in rec['delivered'].items()]
    ui.table(pd.DataFrame(rows))

with tabs[1]:
    st.subheader('Each option on the same state'
                 + (' (disrupted)' if kind != 'Nothing' else ' (no disruption applied)'))
    combos = [([], 'Do nothing')] + [(groups[g], g) for g in groups]
    if len(chosen_groups) > 1:
        combos.append((chosen_ids, 'Everything selected'))
    out = []
    prog = st.progress(0.0)
    for i, (ids, name) in enumerate(combos):
        r = netmodel.solve(work, use_options=ids, label=name)
        prog.progress((i + 1) / len(combos))
        if r['status'] != 'optimal':
            continue
        out.append(dict(Option=name, Delivered=round(r['delivered_total'], 1),
                        Contribution=round(r['contribution']), Delay=round(r['delay_cost']),
                        **{'End-of-horizon cost': round(r['terminal_cost']),
                           'Recovery cost': round(r['recovery_cost']),
                           'Net': round(r['net']),
                           'Escalated': round(sum(r.get('escalation', {}).values()), 1),
                           'Binding constraint': netmodel.binding(r, 2)}))
    prog.empty()
    ui.table(pd.DataFrame(out), wide=('Binding constraint',))
    st.caption('A row that matches "Do nothing" exactly is not a bug: a lever that adds '
               'capacity cannot help while the plant is starved of material. That is the '
               'clearest demonstration that material, not capacity, is the binding constraint.')
    st.caption('Every row is solved against the same disrupted network, so the comparison '
               'is like for like. Options in one group (for example the three components '
               'of an air-freight kit) are evaluated together.')

with tabs[2]:
    st.subheader('Revenue at risk, kept apart from confirmed loss')
    st.caption('Units at risk are those not delivered on their due date, oldest order '
               'first, each counted once. They split, with nothing counted twice, into '
               'units recovered late inside the horizon, units carried past the last day, '
               'and units lost because the customer will not wait.')
    rk = []
    for k, r in rec['risk'].items():
        rk.append({'Customer': k.split('|')[0], 'Units at risk': round(r['units_at_risk']),
                   'Recovered late': round(r['recovered_late']),
                   'Carried over': round(r['units_carried']),
                   'Lost': round(r['units_lost']),
                   'Revenue at risk': round(r['revenue_at_risk']),
                   'Confirmed revenue loss': round(r['revenue_lost']),
                   'Contribution lost': round(r['contribution_lost'])})
    t = rec['risk_total']
    rk.append({'Customer': 'Total', 'Units at risk': round(t['units_at_risk']),
               'Recovered late': round(t['recovered_late']),
               'Carried over': round(t['units_carried']), 'Lost': round(t['units_lost']),
               'Revenue at risk': round(t['revenue_at_risk']),
               'Confirmed revenue loss': round(t['revenue_lost']),
               'Contribution lost': round(t['contribution_lost'])})
    ui.table(pd.DataFrame(rk))
    st.write(f"Without recovery: revenue at risk {money(dis['risk_total']['revenue_at_risk'])}, "
             f"confirmed loss {money(dis['risk_total']['revenue_lost'])}. With the recommended "
             f"recovery: {money(t['revenue_at_risk'])} and {money(t['revenue_lost'])}.")

with tabs[3]:
    st.subheader('The network as the model read it')
    a, b = st.columns(2)
    a.write('**Nodes**')
    a.dataframe(pd.DataFrame([dict(Id=k, Name=v['name'], Type=v['type'])
                              for k, v in net['nodes'].items()]),
                hide_index=True, width='stretch')
    b.write('**Materials**')
    b.dataframe(pd.DataFrame([dict(Id=k, Name=v['name']) for k, v in net['materials'].items()]),
                hide_index=True, width='stretch')
    st.write('**Lanes**')
    st.dataframe(pd.DataFrame([dict(Id=k, From=v['frm'], To=v['to'], Material=v['material'],
                                    **{'Lead days': v['lead'],
                                       'Cost per unit': v['cost'],
                                       'Enabled': v['enabled']})
                               for k, v in net['lanes'].items()]),
                 hide_index=True, width='stretch')
    st.write('**Bill of materials**')
    st.dataframe(pd.DataFrame([dict(Node=x['node'], Output=x['out'], Input=x['inp'],
                                    **{'Qty per unit': x['qty']}) for x in net['bom']]),
                 hide_index=True, width='stretch')
    st.write('**Recovery options**')
    st.dataframe(pd.DataFrame([dict(Group=o['group'], Id=o['id'], Label=o['label'],
                                    Type=o['kind'], Node=o['node'], Material=o['material'],
                                    Max=o['max_qty'], **{'Lead days': o['lead'],
                                                         'Cost per unit': o['cost'],
                                                         'Qualified': o['qualified']})
                               for o in net['options']]),
                 hide_index=True, width='stretch')

with tabs[4]:
    st.subheader('The plan, period by period')
    ui.table(pd.DataFrame(rec['rows']))
    cum, chart = {}, []
    for d in rec['days']:
        row = {'Day': d}
        for k in rec['delivered']:
            c0 = k.split('|')[0]
            got = next((r.get(f'deliver {c0}', 0) for r in rec['rows'] if r['day'] == d), 0)
            cum[c0] = cum.get(c0, 0) + got
            row[c0] = cum[c0]
        chart.append(row)
    st.line_chart(pd.DataFrame(chart).set_index('Day'))
    st.caption('Cumulative delivery by customer.')

with tabs[5]:
    st.subheader('Approval and override trail')
    actions = ', '.join(f'{rec["option_labels"][k]} {v:,.0f}'
                        for k, v in rec['options'].items() if v > 0.5) or 'no recovery action'
    fp, _ = auditlog.fingerprint(work)
    st.write(f'**Proposed:** {actions}  ·  **Cost:** {money(rec["recovery_cost"])}  ·  '
             f'**Inputs fingerprint:** `{fp}`')
    who = st.text_input('Approver name')
    why = st.text_area('Override reason (only if overriding)', height=80)
    c1, c2 = st.columns(2)

    def record(status, reason=''):
        return auditlog.append('net', label, actions, rec['recovery_cost'],
                               netmodel.binding(rec, 1), status, who.strip(), work, reason)

    if c1.button('Approve', type='primary', width='stretch'):
        if not who.strip():
            st.warning('Enter an approver name first.')
        else:
            st.success(f'Approved and logged as {record("APPROVED")}.')
    if c2.button('Override', width='stretch'):
        if not who.strip() or not why.strip():
            st.warning('An override needs both an approver and a reason.')
        else:
            st.warning(f'Override logged as {record("OVERRIDDEN", why.strip())}.')
    st.dataframe(auditlog.read('net'), hide_index=True, width='stretch')
    st.download_button('Download the decision record (CSV, with inputs)',
                       auditlog.csv_bytes('net'), file_name='decision_record.csv')
    st.caption('The record is append-only: the database refuses edits and deletes. Each row '
               'keeps a copy of the inputs it was decided on. On Streamlit Community Cloud '
               'the disk is wiped when the app sleeps, so download the record after a session.')
