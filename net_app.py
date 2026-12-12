"""Supply network digital twin - upload your own network and plan it.

    py -m streamlit run net_app.py
"""
import os, csv, copy, datetime, warnings
warnings.filterwarnings('ignore')
import pandas as pd
import streamlit as st
import netmodel, net_template

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, 'network_template.xlsx')
LOG = os.path.join(HERE, 'network_approval_log.csv')
LOG_COLS = ['timestamp', 'rec_id', 'scenario', 'actions', 'cost',
            'binding_constraint', 'status', 'approver', 'override_reason']

st.set_page_config(page_title='Supply network twin', layout='wide')


def read_log():
    return pd.read_csv(LOG) if os.path.exists(LOG) else pd.DataFrame(columns=LOG_COLS)


def write_log(row):
    new = not os.path.exists(LOG)
    with open(LOG, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLS)
        if new:
            w.writeheader()
        w.writerow(row)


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

st.sidebar.divider()
st.sidebar.title('Recovery options')
available = [o for o in net['options'] if o['enabled'] and o['qualified']]
blocked = [o for o in net['options'] if o['enabled'] and not o['qualified']]
chosen_ids = [o['id'] for o in available
              if st.sidebar.checkbox(o['label'], True, key='opt_' + o['id'])]
for o in blocked:
    st.sidebar.caption(f"{o['label']} - not qualified, so the model will not use it")

# ---------------------------------------------------------------- solve
with st.spinner('Solving the network...'):
    base = netmodel.solve(net, use_options=[], label='base')
    dis = netmodel.solve(work, use_options=[], label='dis')
    rec = netmodel.solve(work, use_options=chosen_ids, label='rec')

if rec['status'] != 'optimal':
    st.error('No feasible plan. Check capacities, lead times and the horizon.')
    st.stop()

net_val = rec['contribution'] - rec['delay_cost'] - rec['recovery_cost']

st.title('Supply network digital twin')
st.caption(f'{label}  ·  days {net["first"]} to {net["last"]}  ·  running on {origin}')
if up is None:
    st.info('**Running on the built-in example network.** Download the template in the '
            'sidebar, replace the rows with your own nodes, lanes, materials and demand, '
            'and upload it. Nothing is hardcoded.')

c = st.columns(5)
c[0].metric('Delivered', f"{rec['delivered_total']:,.0f}",
            f"{rec['delivered_total'] - dis['delivered_total']:+,.0f} vs no action")
c[1].metric('Demanded', f"{rec['demanded_total']:,.0f}")
c[2].metric('Contribution', f"{rec['contribution']:,.0f}")
c[3].metric('Delay + recovery cost', f"{rec['delay_cost'] + rec['recovery_cost']:,.0f}")
c[4].metric('Net value', f"{net_val:,.0f}")

esc = {k: v for k, v in rec.get('escalation', {}).items() if v > 0.5}
if esc:
    st.error('Hard commitments that cannot be met, escalated rather than relaxed: '
             + ', '.join(f'{k} short by {v:,.0f}' for k, v in esc.items()))

tabs = st.tabs(['Recommendation', 'Options', 'Network', 'Plan', 'Approval log'])

with tabs[0]:
    lost = base['delivered_total'] - dis['delivered_total']
    if lost > 0.5:
        st.write(f"- Without action this disruption costs **{lost:,.0f} units**: "
                 f"deliveries fall from {base['delivered_total']:,.0f} to "
                 f"{dis['delivered_total']:,.0f}.")
    else:
        cover = dis['delivered_total'] / max(dis['demanded_total'], 1)
        st.write(f"- No disruption applied. The undisturbed network covers "
                 f"**{cover:.0%}** of demand: {dis['delivered_total']:,.0f} of "
                 f"{dis['demanded_total']:,.0f} units.")
    used = {rec['option_labels'][k]: v for k, v in rec['options'].items() if v > 0.5}
    if used:
        st.write('- Recommended: ' + ', '.join(f'**{k}** {v:,.0f} units'
                                               for k, v in used.items())
                 + f" at a recovery cost of **{rec['recovery_cost']:,.0f}**, "
                   f"lifting delivery to {rec['delivered_total']:,.0f} units.")
    else:
        st.write('- No recovery option improves on doing nothing under these settings.')
    st.write(f"- Binding constraint: **{netmodel.binding(rec, 3)}**")

    st.subheader('Delivery by customer')
    rows = [dict(Customer=k.split('|')[0], Material=k.split('|')[1],
                 Demanded=rec['demanded'][k], Delivered=round(v, 1),
                 Short=round(rec['demanded'][k] - v, 1),
                 **{'Fill rate': f"{v / rec['demanded'][k]:.0%}" if rec['demanded'][k] else '-'})
            for k, v in rec['delivered'].items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')

with tabs[1]:
    st.subheader('Each option on the same disrupted state')
    combos = [([], 'Do nothing')] + [([o['id']], o['label']) for o in available]
    if len(available) > 1:
        combos.append((chosen_ids, 'Everything selected'))
    out = []
    prog = st.progress(0.0)
    for i, (ids, name) in enumerate(combos):
        r = netmodel.solve(work, use_options=ids, label=name)
        prog.progress((i + 1) / len(combos))
        if r['status'] != 'optimal':
            continue
        out.append(dict(Option=name, Delivered=round(r['delivered_total'], 1),
                        Contribution=r['contribution'], Delay=r['delay_cost'],
                        **{'Recovery cost': r['recovery_cost'],
                           'Net': round(r['contribution'] - r['delay_cost'] - r['recovery_cost'], 2),
                           'Escalated': round(sum(r.get('escalation', {}).values()), 1),
                           'Binding constraint': netmodel.binding(r, 2)}))
    prog.empty()
    st.dataframe(pd.DataFrame(out), hide_index=True, width='stretch')
    st.caption('Every row is solved against the same disrupted network, so the '
               'comparison is like for like.')

with tabs[2]:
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

with tabs[3]:
    st.subheader('The plan, period by period')
    st.dataframe(pd.DataFrame(rec['rows']), hide_index=True, width='stretch')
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

with tabs[4]:
    st.subheader('Approval and override trail')
    actions = ', '.join(f'{rec["option_labels"][k]} {v:,.0f}'
                        for k, v in rec['options'].items() if v > 0.5) or 'no recovery action'
    st.write(f'**Proposed:** {actions}  ·  **Cost:** {rec["recovery_cost"]:,.0f}')
    who = st.text_input('Approver name')
    why = st.text_area('Override reason (only if overriding)', height=80)
    c1, c2 = st.columns(2)
    stamp = lambda s, r: dict(
        timestamp=datetime.datetime.now().isoformat(timespec='seconds'),
        rec_id=f'NET-{len(read_log()) + 1:03d}', scenario=label, actions=actions,
        cost=round(rec['recovery_cost'], 2), binding_constraint=netmodel.binding(rec, 1),
        status=s, approver=who.strip(), override_reason=r)
    if c1.button('Approve', type='primary', width='stretch'):
        if not who.strip():
            st.warning('Enter an approver name first.')
        else:
            write_log(stamp('APPROVED', '')); st.success('Approved and logged.')
    if c2.button('Override', width='stretch'):
        if not who.strip() or not why.strip():
            st.warning('An override needs both an approver and a reason.')
        else:
            write_log(stamp('OVERRIDDEN', why.strip())); st.warning('Override logged.')
    st.dataframe(read_log(), hide_index=True, width='stretch')
