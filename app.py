"""ABC Components digital twin - the operator's app.

    pip install streamlit
    streamlit run app.py
"""
import os, csv, datetime, warnings
warnings.filterwarnings('ignore')
import pandas as pd
import streamlit as st

import config as C, engine, scenarios as S, agent, report, inputs_io

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'approval_log.csv')
LOG_COLS = ['timestamp', 'rec_id', 'scenario', 'proposed_action', 'cost',
            'binding_constraint', 'status', 'approver', 'override_reason']

st.set_page_config(page_title='ABC digital twin', layout='wide')


def log_rows():
    if not os.path.exists(LOG):
        return pd.DataFrame(columns=LOG_COLS)
    return pd.read_csv(LOG)


def append_log(row):
    new = not os.path.exists(LOG)
    with open(LOG, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLS)
        if new:
            w.writeheader()
        w.writerow(row)


# ------------------------------------------------------------- sidebar
st.sidebar.title('Inputs')

TEMPLATE = os.path.join(HERE, 'inputs_template.xlsx')
if not os.path.exists(TEMPLATE):
    inputs_io.write_template(TEMPLATE)
with open(TEMPLATE, 'rb') as fh:
    st.sidebar.download_button('Download the inputs template', fh.read(),
                               file_name='inputs_template.xlsx', width='stretch')

uploaded_file = st.sidebar.file_uploader(
    'Upload your filled-in workbook', type=['xlsx'],
    help='Arrivals, demand, capacity, commercial assumptions and recovery options. '
         'Any sheet you leave out keeps the source value.')

uploaded = False
upload_msgs = []
if uploaded_file is not None:
    try:
        uploaded_inputs, uploaded_commercial, upload_msgs = inputs_io.read_inputs(uploaded_file)
        inputs_io.apply_commercial(uploaded_commercial)
        uploaded = True
        st.sidebar.success('Loaded: ' + ', '.join(upload_msgs))
    except Exception as exc:
        st.sidebar.error(f'Could not read that workbook: {exc}')

st.sidebar.divider()
st.sidebar.title('Scenario')
mode = st.sidebar.radio('Define the disruption',
                        ['No disruption', 'From an alert', 'Set it manually'])

scenario = None
scenario_label = 'Baseline, no disruption'

if mode == 'From an alert':
    txt = st.sidebar.text_area(
        'Paste the alert',
        'Customs have placed an export licence hold on the shipment due day 66. '
        'Expected to clear in 6 days.', height=110)
    parsed = agent.parse_alert(txt)
    if parsed:
        st.sidebar.success(f"Agent reads this as: {parsed['reading']}")
        scenario = parsed
        scenario_label = parsed['reading']
    else:
        st.sidebar.warning('The agent could not turn this into a scenario. '
                           'Use "Set it manually".')

elif mode == 'Set it manually':
    kind = st.sidebar.selectbox('Disruption type',
                                ['shipment_delay', 'capacity_cut', 'material_shortage'])
    if kind == 'shipment_delay':
        frm = st.sidebar.selectbox('Shipment due on day', [61, 66, 73], index=1)
        to = st.sidebar.slider('Now arriving on day', frm, 85, min(frm + 6, 85))
        scenario = dict(kind='shipment_delay', from_day=frm, to_day=to)
        scenario_label = f'Shipment due day {frm} arrives day {to}'
    elif kind == 'capacity_cut':
        a, b = st.sidebar.slider('Days affected', C.FIRST, C.LAST, (63, 65))
        sev = st.sidebar.slider('Severity', 0.0, 1.0, 0.30, 0.05)
        scenario = dict(kind='capacity_cut', start=a, end=b, severity=sev)
        scenario_label = f'Capacity down {sev:.0%}, days {a}-{b}'
    else:
        day = st.sidebar.selectbox('Receipt on day', [61, 66, 73], index=1)
        comp = st.sidebar.selectbox('Component', C.COMPONENTS)
        sev = st.sidebar.slider('Shortfall', 0.0, 1.0, 0.50, 0.05)
        scenario = dict(kind='material_shortage', day=day, component=comp, severity=sev)
        scenario_label = f'{comp} receipt day {day} down {sev:.0%}'

st.sidebar.divider()
st.sidebar.subheader('Recovery options available')
use_air = st.sidebar.checkbox('Air freight', True)
use_ot = st.sidebar.checkbox('Overtime', True)
use_alt = st.sidebar.checkbox('Alternate supplier', True)

if uploaded:
    st.sidebar.caption('Recovery parameters are coming from your uploaded workbook.')
    air_prem = air_lead = air_max = alt_prem = alt_lead = None
else:
  with st.sidebar.expander('Recovery parameters', expanded=False):
      air_prem = st.slider('Air premium, $/kit', 100, 900, int(C.RECOVERY['air']['premium_per_kit']), 20)
      air_lead = st.slider('Air lead time, days', 1, 20, C.RECOVERY['air']['lead_days'])
      air_max = st.slider('Air capacity, kits', 0, 1500, C.RECOVERY['air']['max_kits'], 50)
      alt_prem = st.slider('Alternate premium, $/kit', 100, 1200, int(C.RECOVERY['alternate']['premium_per_kit']), 25)
      alt_lead = st.slider('Alternate qualification, days', 1, 20, C.RECOVERY['alternate']['lead_days'])

if uploaded:
    st.sidebar.caption('Commercial assumptions are coming from your uploaded workbook, '
                       'so the sliders below are off.')
else:
    with st.sidebar.expander('Commercial assumptions'):
        C.SEGMENTS['EV']['margin'] = st.slider(
            'EV margin', 0.02, 0.30, C.SEGMENTS['EV']['margin'], 0.01)
        C.SEGMENTS['IND']['margin'] = st.slider(
            'Industrial margin', 0.02, 0.30, C.SEGMENTS['IND']['margin'], 0.01)
        C.SEGMENTS['EV']['penalty_pct_per_day'] = st.slider(
            'EV delay penalty, % of price per day', 0.000, 0.030,
            C.SEGMENTS['EV']['penalty_pct_per_day'], 0.001, format='%.3f')
        C.SEGMENTS['EV']['tier1_minimum'] = st.slider(
            'EV ring-fenced commitment, packs', 0, 3000,
            C.SEGMENTS['EV']['tier1_minimum'], 100)

use = tuple(k for k, on in (('air', use_air), ('overtime', use_ot),
                            ('alternate', use_alt)) if on)

# ---------------------------------------------------------------- solve
base = uploaded_inputs if uploaded else engine.base_inputs()
if not uploaded:
    base['recovery']['air'].update(premium_per_kit=air_prem, lead_days=air_lead, max_kits=air_max)
    base['recovery']['alternate'].update(premium_per_kit=alt_prem, lead_days=alt_lead)
air_prem = base['recovery']['air']['premium_per_kit']
air_lead = base['recovery']['air']['lead_days']
alt_prem = base['recovery']['alternate']['premium_per_kit']
alt_lead = base['recovery']['alternate']['lead_days']

if scenario:
    kw = {k: v for k, v in scenario.items() if k not in ('kind', 'reading')}
    disrupted_inputs = engine.apply_disruption(base, scenario['kind'], **kw)
else:
    disrupted_inputs = base

baseline = engine.optimise(base, use=(), label='baseline')
disrupted = engine.optimise(disrupted_inputs, use=(), label='disrupted')
rec = engine.optimise(disrupted_inputs, use=use, label='recommended')

if rec['status'] != 'optimal':
    st.error('No feasible plan under these settings.')
    st.stop()

supply = S.supply_profile(rec, disrupted_inputs)
bench = [S.allocate(r, supply, disrupted_inputs['demand'])
         for r in ('pro_rata', 'fcfs', 'policy_tier')]
options = S.option_comparison(disrupted_inputs)
routing = agent.route_approval(rec)

# ----------------------------------------------------------------- page
st.title('ABC Components supply network digital twin')
st.caption(f'{scenario_label}  ·  planning horizon days {C.FIRST} to {C.LAST}  ·  '
           + ('inputs from your uploaded workbook'
              if uploaded else 'inputs from the source dataset')
           + '  ·  figures are illustrative, see the assumptions register')

if uploaded:
    st.success('**Running on your uploaded workbook.** Loaded ' + ', '.join(upload_msgs)
               + '. Remove the file in the sidebar to go back to the source dataset.')
else:
    st.info('**Running on the published source dataset.** '
            'Download the inputs template in the sidebar, edit the yellow cells and '
            'upload it to drive the model with your own numbers. There is no button to '
            'press - the plan re-solves the moment a file lands.')

net = rec['contribution'] - rec['delay_cost'] - rec['recovery_cost']
base_net = baseline['contribution'] - baseline['delay_cost']
cols = st.columns(5)
cols[0].metric('Packs delivered', f"{rec['delivered_total']:,.0f}",
               f"{rec['delivered_total'] - disrupted['delivered_total']:+,.0f} vs no action")
cols[1].metric('Contribution', f"${rec['contribution']:,.0f}")
cols[2].metric('Delay penalties', f"${rec['delay_cost']:,.0f}")
cols[3].metric('Recovery cost', f"${rec['recovery_cost']:,.0f}")
cols[4].metric('Net value', f"${net:,.0f}", f"{net - base_net:+,.0f} vs baseline")

short = sum(rec['tier1_shortfall'].values())
if short > 0.5:
    st.error(f'Tier-1 commitment short by {short:,.0f} packs. Escalated, not relaxed.')

tabs = st.tabs(['Recommendation', 'Options', 'Allocation', 'Plan', 'Approval log'])

with tabs[0]:
    st.subheader('What the twin recommends')
    for line in agent.explain(baseline, disrupted, rec, options, bench):
        st.write('- ' + line)
    st.divider()
    st.subheader('Actions')
    st.dataframe(pd.DataFrame([
        dict(Action='Air-freight component kits', Quantity=rec['air_kits'],
             Cost=rec['air_kits'] * air_prem, Arrives=C.FIRST + air_lead),
        dict(Action='Qualified alternate supplier', Quantity=rec['alt_kits'],
             Cost=rec['alt_kits'] * alt_prem, Arrives=C.FIRST + alt_lead),
        dict(Action='Overtime', Quantity=rec['overtime_packs'],
             Cost=rec['overtime_packs'] * C.RECOVERY['overtime']['cost_per_pack'],
             Arrives='immediate'),
    ]), hide_index=True, width='stretch')
    st.info(f"Approval required from: {', '.join(routing['approvers'])}. {routing['note']}")

with tabs[1]:
    st.subheader('Every option, same disrupted state')
    df = pd.DataFrame(options)
    df['net'] = df['contribution'] - df['delay'] - df['recovery_cost']
    df = df[['option', 'delivered', 'air', 'alt', 'ot', 'contribution', 'delay',
             'recovery_cost', 'net', 'tier1_shortfall', 'binding']]
    df.columns = ['Option', 'Packs', 'Air kits', 'Alt kits', 'Overtime',
                  'Contribution', 'Delay', 'Recovery cost', 'Net',
                  'Tier-1 short', 'Binding constraint']
    st.dataframe(df, hide_index=True, width='stretch')
    st.caption('An option that leaves the tier-1 commitment unmet is escalated, never chosen.')

with tabs[2]:
    st.subheader('Does the policy beat a simple rule?')
    names = {'pro_rata': 'Pro rata', 'fcfs': 'First come, first served',
             'policy_tier': 'Simple priority tier'}
    rows = [dict(Rule=names[a['rule']], EV=a['delivered']['EV'],
                 Industrial=a['delivered']['IND'], Grid=a['delivered']['GRID'],
                 Contribution=a['contribution'], Delay=a['delay_cost'],
                 Net=a['net'] - rec['recovery_cost'],
                 **{'Tier-1 met': 'yes' if a['tier1_met'] else 'NO'}) for a in bench]
    rows.append(dict(Rule='Optimised policy', EV=rec['delivered']['EV'],
                     Industrial=rec['delivered']['IND'], Grid=rec['delivered']['GRID'],
                     Contribution=rec['contribution'], Delay=rec['delay_cost'],
                     Net=net, **{'Tier-1 met': 'yes'}))
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
    best = max(r['net'] - rec['recovery_cost'] for r in bench)
    st.success(f'The optimised policy beats the best simple rule by ${net - best:,.0f}.')

with tabs[3]:
    st.subheader('Cumulative demand against cumulative supply')
    cum_s, cum_d, chart = 0, 0, []
    dem_all = disrupted_inputs['demand']
    for d in C.HORIZON:
        cum_s += supply[d]
        cum_d += sum(dem_all[s][d] for s in dem_all)
        chart.append(dict(Day=d, Demand=cum_d, Supply=cum_s))
    st.line_chart(pd.DataFrame(chart).set_index('Day'))
    st.subheader('The plan, day by day')
    st.dataframe(pd.DataFrame(rec['rows']), hide_index=True, width='stretch')
    st.caption('Marginal value is the shadow price on the finished-goods balance: '
               'the ceiling on what to pay to expedite one pack to that day.')

with tabs[4]:
    st.subheader('Approval and override trail')
    action = (f"Air {rec['air_kits']:.0f} kits, alternate {rec['alt_kits']:.0f} kits, "
              f"overtime {rec['overtime_packs']:.0f} packs")
    st.write(f'**Proposed:** {action}  ·  **Cost:** ${rec["recovery_cost"]:,.0f}')
    who = st.text_input('Approver name')
    reason = st.text_area('Override reason (only if overriding)', height=80)
    c1, c2 = st.columns(2)
    if c1.button('Approve', type='primary', width='stretch'):
        if not who.strip():
            st.warning('Enter an approver name first.')
        else:
            append_log(dict(timestamp=datetime.datetime.now().isoformat(timespec='seconds'),
                            rec_id=f'REC-{len(log_rows())+1:03d}', scenario=scenario_label,
                            proposed_action=action, cost=round(rec['recovery_cost'], 2),
                            binding_constraint=S.binding_constraints(rec, top=1),
                            status='APPROVED', approver=who.strip(), override_reason=''))
            st.success('Approved and logged.')
    if c2.button('Override', width='stretch'):
        if not who.strip() or not reason.strip():
            st.warning('An override needs both an approver and a reason.')
        else:
            append_log(dict(timestamp=datetime.datetime.now().isoformat(timespec='seconds'),
                            rec_id=f'REC-{len(log_rows())+1:03d}', scenario=scenario_label,
                            proposed_action=action, cost=round(rec['recovery_cost'], 2),
                            binding_constraint=S.binding_constraints(rec, top=1),
                            status='OVERRIDDEN', approver=who.strip(),
                            override_reason=reason.strip()))
            st.warning('Override logged against the recommendation.')
    st.dataframe(log_rows(), hide_index=True, width='stretch')
    st.divider()
    st.download_button('Download the executive summary',
                       agent.draft_summary(scenario_label, baseline, disrupted, rec, bench),
                       file_name='abc_twin_summary.txt')
