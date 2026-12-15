"""ABC Components digital twin - the operator's app.

    py -m streamlit run app.py
"""
import os, warnings
from copy import deepcopy
warnings.filterwarnings('ignore')
import pandas as pd
import streamlit as st

import config as C, engine, scenarios as S, agent, inputs_io, auditlog, ui

HERE = os.path.dirname(os.path.abspath(__file__))

usd = lambda x: f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"

# ------------------------------------------------------------- sidebar
st.sidebar.title('Set up the run')
st.sidebar.caption('Three steps. The plan re-solves the moment anything changes — '
                   'there is no button to press.')

# --- step 1 ------------------------------------------------------------
st.sidebar.markdown('### 1 · Your numbers')

TEMPLATE = os.path.join(HERE, 'inputs_template.xlsx')
if not os.path.exists(TEMPLATE):
    inputs_io.write_template(TEMPLATE)

uploaded_file = st.sidebar.file_uploader(
    'Upload a filled-in workbook', type=['xlsx'],
    help='Arrivals, demand, capacity, commercial assumptions and recovery options. '
         'Any sheet you leave out keeps the source value.')

uploaded = False
upload_msgs = []
if uploaded_file is not None:
    try:
        uploaded_inputs, uploaded_commercial, upload_msgs = inputs_io.read_inputs(uploaded_file)
        inputs_io.apply_commercial(uploaded_commercial, uploaded_inputs)
        uploaded = True
        st.sidebar.success('Loaded: ' + ', '.join(upload_msgs))
    except Exception as exc:
        st.sidebar.error(f'Could not read that workbook: {exc}')

if not uploaded:
    with open(TEMPLATE, 'rb') as fh:
        st.sidebar.download_button('Download the blank template', fh.read(),
                                   file_name='inputs_template.xlsx', width='stretch')
    st.sidebar.caption('Or skip this — the published source dataset is loaded already.')

# Every run starts from a fresh copy. Sliders change THIS copy only, so two
# people using the app at once never change each other's numbers.
base = deepcopy(uploaded_inputs) if uploaded else engine.base_inputs()

# --- step 2 ------------------------------------------------------------
st.sidebar.markdown('### 2 · What went wrong')
mode = st.sidebar.radio('How do you want to describe it?',
                        ['Nothing — show the baseline',
                         'Paste an alert and let the agent read it',
                         'Set it myself'],
                        label_visibility='collapsed')

scenario = None
scenario_label = 'Baseline, no disruption'

if mode.startswith('Paste'):
    txt = st.sidebar.text_area(
        'Paste the alert',
        'Customs have placed an export licence hold on the shipment due day 66. '
        'Expected to clear in 6 days.', height=110)
    parsed = agent.parse_alert(txt)
    if parsed:
        st.sidebar.success(f"Read as: {parsed['reading']}")
        scenario = parsed
        scenario_label = parsed['reading']
    else:
        st.sidebar.warning('The agent could not turn this into a scenario. Use "Set it myself".')

elif mode.startswith('Set it myself'):
    kind = st.sidebar.selectbox('Type',
                                ['shipment_delay', 'capacity_cut', 'material_shortage'],
                                format_func={'shipment_delay': 'A shipment is late',
                                             'capacity_cut': 'The plant loses capacity',
                                             'material_shortage': 'A receipt is short or rejected'}.get)
    if kind == 'shipment_delay':
        frm = st.sidebar.selectbox('Shipment due on day', [61, 66, 73], index=1)
        to = st.sidebar.slider('Now arriving on day', frm, 85, min(frm + 6, 85))
        scenario = dict(kind='shipment_delay', from_day=frm, to_day=to)
        scenario_label = f'Shipment due day {frm} arrives day {to}'
    elif kind == 'capacity_cut':
        a, b = st.sidebar.slider('Days affected', C.FIRST, C.LAST, (63, 65))
        sev = st.sidebar.slider('How much capacity is lost', 0.0, 1.0, 0.30, 0.05)
        scenario = dict(kind='capacity_cut', start=a, end=b, severity=sev)
        scenario_label = f'Capacity down {sev:.0%}, days {a}-{b}'
    else:
        day = st.sidebar.selectbox('Receipt on day', [61, 66, 73], index=1)
        comp = st.sidebar.selectbox('Component', C.COMPONENTS)
        sev = st.sidebar.slider('How much is missing', 0.0, 1.0, 0.50, 0.05)
        scenario = dict(kind='material_shortage', day=day, component=comp, severity=sev)
        scenario_label = f'{comp} receipt day {day} down {sev:.0%}'

# --- step 3 ------------------------------------------------------------
st.sidebar.markdown('### 3 · What we are allowed to do')
st.sidebar.caption('Untick anything that is not available this week.')
use_air = st.sidebar.checkbox('Air freight', True,
                              help='Cargo aircraft only, DG Class 9 — lithium cells cannot fly passenger.')
use_alt = st.sidebar.checkbox('Alternate supplier', True)
use_rep = st.sidebar.checkbox('Reposition stock from the second DC', True)
use_ot = st.sidebar.checkbox('Overtime at the plant', True)

R = base['recovery']
st.sidebar.divider()
if uploaded:
    st.sidebar.caption('Recovery and commercial parameters come from your workbook, '
                       'so the sliders below are switched off.')
else:
    with st.sidebar.expander('Change the recovery assumptions'):
        R['air']['premium_per_kit'] = st.slider('Air premium, $/kit', 100, 900, int(R['air']['premium_per_kit']), 20)
        R['air']['lead_days'] = st.slider('Air lead time, days', 1, 20, R['air']['lead_days'])
        R['air']['max_kits'] = st.slider('Air capacity, kits', 0, 1500, R['air']['max_kits'], 50)
        R['alternate']['premium_per_kit'] = st.slider('Alternate premium, $/kit', 100, 1200, int(R['alternate']['premium_per_kit']), 25)
        R['alternate']['lead_days'] = st.slider('Alternate qualification, days', 1, 20, R['alternate']['lead_days'])
        R['reposition']['max_packs'] = st.slider('Packs at the second DC', 0, 400, R['reposition']['max_packs'], 10)
        R['reposition']['cost_per_pack'] = st.slider('Repositioning cost, $/pack', 50, 600, int(R['reposition']['cost_per_pack']), 10)
    G = base['segments']
    with st.sidebar.expander('Change the commercial assumptions'):
        st.caption('Illustrative values with documented rationale. No client ratios are used.')
        G['EV']['margin'] = st.slider('EV margin', 0.02, 0.30, G['EV']['margin'], 0.01)
        G['IND']['margin'] = st.slider('Industrial margin', 0.02, 0.30, G['IND']['margin'], 0.01)
        G['EV']['penalty_pct_per_day'] = st.slider(
            'EV delay penalty, % of price per day', 0.000, 0.030,
            G['EV']['penalty_pct_per_day'], 0.001, format='%.3f')
        G['EV']['tier1_minimum'] = st.slider(
            'EV ring-fenced commitment, packs', 0, 3000, G['EV']['tier1_minimum'], 100)
        G['EV']['strategic_weight'] = st.slider(
            'EV strategic weight, $/pack', 0, 1000, int(G['EV']['strategic_weight']), 25,
            help='A priority set by Supply Planning with Sales. It steers the plan towards the '
                 'strategic account but is not money, so it is excluded from every reported figure.')
        G['EV']['lost_share'] = st.slider(
            'EV packs lost if still owed on day 74', 0.0, 1.0, G['EV']['lost_share'], 0.05)

use = tuple(k for k, on in (('air', use_air), ('overtime', use_ot),
                            ('alternate', use_alt), ('reposition', use_rep)) if on)

# ---------------------------------------------------------------- solve
if scenario:
    kw = {k: v for k, v in scenario.items() if k not in ('kind', 'reading')}
    disrupted_inputs = engine.apply_disruption(base, scenario['kind'], **kw)
else:
    disrupted_inputs = base

baseline = engine.optimise(base, use=(), label='baseline')
baseline_best = engine.optimise(base, use=use, label='baseline_best')
disrupted = engine.optimise(disrupted_inputs, use=(), label='disrupted')
rec = engine.optimise(disrupted_inputs, use=use, label='recommended')

if rec['status'] != 'optimal':
    st.error('No feasible plan under these settings.')
    st.stop()

bench = S.benchmarks(rec, disrupted_inputs)
options = S.option_comparison(disrupted_inputs, allowed=use)
routing = agent.route_approval(rec)

# ----------------------------------------------------------------- page
st.title('ABC Components supply network digital twin')
st.caption(f'{scenario_label}  ·  planning horizon days {C.FIRST} to {C.LAST}  ·  '
           + ('inputs from your uploaded workbook'
              if uploaded else 'inputs from the published source dataset')
           + '  ·  money in USD, figures illustrative')

# ---- the answer, in one sentence -------------------------------------
gain = rec['delivered_total'] - disrupted['delivered_total']
value = rec['net'] - disrupted['net']
short = sum(rec['tier1_shortfall'].values())

with st.container(border=True):
    if not scenario:
        st.markdown(f"#### Nothing is wrong. The plan delivers "
                    f"**{baseline['delivered_total']:,.0f} packs** over the next "
                    f"{len(C.HORIZON)} days.")
        if rec['delivered_total'] > baseline['delivered_total'] + 0.5:
            st.caption(
                f"Switch the supply levers off in step 3 and that is the number. Left on, the "
                f"plan reaches {rec['delivered_total']:,.0f} packs, because at these prices more "
                f"components are worth buying even when nothing is wrong. "
                f"Describe a disruption in step 2 to see what changes.")
        else:
            st.caption('Describe a disruption in step 2 of the sidebar to see what changes.')
    elif gain < 0.5:
        st.markdown(f"#### No action helps. Delivery stays at "
                    f"**{rec['delivered_total']:,.0f} packs**.")
        st.caption('Every available lever is either at its ceiling or costs more than it returns.')
    else:
        st.markdown(
            f"#### Doing nothing delivers **{disrupted['delivered_total']:,.0f} packs**. "
            f"The recommended actions deliver **{rec['delivered_total']:,.0f}** — "
            f"**{gain:,.0f} more** — for {ui.short_money(rec['recovery_cost'])}, "
            f"worth **{ui.short_money(value)}** more overall.")
        st.caption(f"Approval needed from: {', '.join(routing['approvers'])}. "
                   f"Details in **What should we do?** below.")

    if short > 0.5:
        st.error(f'The tier-1 commitment is short by {short:,.0f} packs. '
                 f'This is escalated, never quietly relaxed — a human has to decide.')

# ---- the numbers ------------------------------------------------------
vs = 'vs doing nothing' if scenario else 'vs no recovery actions'
cols = st.columns(3)
cols[0].metric('Packs delivered', f"{rec['delivered_total']:,.0f}",
               f"{gain:+,.0f} {vs}")
cols[1].metric('Net value', ui.short_money(rec['net']),
               f"{value:+,.0f} {vs}",
               help='Contribution less delay penalties, end-of-horizon cost and recovery cost. '
                    'The strategic weight is excluded. Exactly ' + ui.exact_money(rec['net']) + '.')
cols[2].metric('What recovery costs', ui.short_money(rec['recovery_cost']),
               help='Exactly ' + ui.exact_money(rec['recovery_cost']) + '.')

cols = st.columns(3)
cols[0].metric('Revenue at risk', ui.short_money(rec['risk_total']['revenue_at_risk']),
               help='Packs not delivered on their due date, at price. This is exposure you can '
                    'still recover, not money lost. Exactly '
                    + ui.exact_money(rec['risk_total']['revenue_at_risk']) + '.')
cols[1].metric('Confirmed loss', ui.short_money(rec['risk_total']['revenue_lost']),
               help='Packs still owed on day 74 that the customer will not wait for. '
                    'This is gone. Exactly '
                    + ui.exact_money(rec['risk_total']['revenue_lost']) + '.')
bind_txt = S.binding_constraints(rec, top=1)
if bind_txt and bind_txt != 'none' and ' (' in bind_txt:
    bind_name, _, bind_price = bind_txt.partition(' (')
    bind_price = bind_price.rstrip(')')
else:
    bind_name, bind_price = (bind_txt or 'none'), ''
# A dual above the escalation charge is the forcing device talking, not a price.
_num = bind_price.replace('$', '').split('/')[0].replace(',', '')
if _num.replace('.', '', 1).isdigit() and float(_num) >= C.ESCALATION_PENALTY / 2:
    bind_price = 'Tier-1 breach'
    bind_name = 'escalated - no price applies until a human decides'
cols[2].metric('What is stopping us', bind_price or '—',
               help='The constraint the plan runs into first, and what one more unit of it '
                    'would be worth. This is a shadow price: it falls out of the solved '
                    'problem and is the ceiling on what to pay to expedite.')
cols[2].caption(bind_name)

with st.expander('New here? How to read this page'):
    st.markdown("""
**The idea.** When there are not enough components to serve every customer, this works out
who gets what, on which day, and what that choice costs.

**The three states.** *Baseline* is nothing going wrong. *Doing nothing* is the disruption
with no response. *Recommended* is the disruption with the best set of actions. The tabs
below compare them.

**Words you will meet**

| Term | What it means |
| --- | --- |
| Binding constraint | The thing you run out of first. The number beside it is what one more unit would be worth. |
| Revenue at risk | Exposure you can still recover by acting. Not a loss. |
| Confirmed loss | Orders the customer will not wait for. Gone. |
| Tier 1 | A hard contractual commitment. Never traded away quietly. |
| End-of-horizon cost | What packs still owed on the last day cost you afterwards. |
""")

tabs = st.tabs(['What should we do?', 'What are the choices?',
                'Better than a simple rule?', 'What is at risk?',
                'How sure are we?', 'The day-by-day plan', 'Sign-off'])

with tabs[0]:
    st.subheader('What the twin recommends')
    for line in agent.explain(baseline, disrupted, rec, options, bench,
                              baseline_best if scenario else None):
        st.write('- ' + line)
    st.divider()
    st.subheader('Actions')
    ad = rec['arrival_days']
    ui.table(pd.DataFrame([
        dict(Action='Air-freight component kits', Quantity=rec['air_kits'],
             Cost=rec['air_kits'] * R['air']['premium_per_kit'], Lands=f"day {ad['air']}"),
        dict(Action='Qualified alternate supplier', Quantity=rec['alt_kits'],
             Cost=rec['alt_kits'] * R['alternate']['premium_per_kit'], Lands=f"day {ad['alternate']}"),
        dict(Action='Reposition packs from second DC', Quantity=rec['repo_packs'],
             Cost=rec['repo_packs'] * R['reposition']['cost_per_pack'],
             Lands=f"at customers day {ad['reposition']}"),
        dict(Action='Overtime', Quantity=rec['overtime_packs'],
             Cost=rec['overtime_packs'] * R['overtime']['cost_per_pack'], Lands='immediate'),
    ]))
    st.info(f"Approval required from: {', '.join(routing['approvers'])}. {routing['note']}")

with tabs[1]:
    st.subheader('Every option, same disrupted state')
    df = pd.DataFrame(options)
    df = df[['option', 'delivered', 'air', 'alt', 'repo', 'ot', 'contribution', 'delay',
             'terminal', 'recovery_cost', 'net', 'revenue_lost', 'tier1_shortfall', 'binding']]
    df.columns = ['Option', 'Packs', 'Air kits', 'Alt kits', 'Repositioned', 'Overtime',
                  'Contribution', 'Delay', 'End-of-horizon cost', 'Recovery cost', 'Net',
                  'Confirmed revenue loss', 'Tier-1 short', 'Binding constraint']
    ui.table(df, wide=('Binding constraint',))
    st.caption('An option that leaves the tier-1 commitment unmet is escalated, never chosen. '
               'End-of-horizon cost is what packs still owed on day 74 cost afterwards.')

with tabs[2]:
    st.subheader('Does the policy beat a simple rule?')
    st.caption('Same disrupted state, same recovery actions, same supply. Only the allocation '
               'rule differs, and every rule is valued the same way as the optimiser.')
    rows = [dict(Rule=a['name'], EV=a['delivered']['EV'],
                 Industrial=a['delivered']['IND'], Grid=a['delivered']['GRID'],
                 Contribution=a['contribution'], Delay=a['delay_cost'],
                 **{'End-of-horizon cost': a['terminal_cost'],
                    'Net after recovery': a['net_after_recovery'],
                    'Tier-1 met': 'yes' if a['tier1_met'] else 'NO'}) for a in bench]
    rows.append(dict(Rule='Optimised policy', EV=rec['delivered']['EV'],
                     Industrial=rec['delivered']['IND'], Grid=rec['delivered']['GRID'],
                     Contribution=rec['contribution'], Delay=rec['delay_cost'],
                     **{'End-of-horizon cost': rec['terminal_cost'],
                        'Net after recovery': rec['net'],
                        'Tier-1 met': 'yes' if short < 0.5 else 'NO'}))
    ui.table(pd.DataFrame(rows))
    best = max(bench, key=lambda r: r['net_after_recovery'])
    st.success(f"The optimised policy beats the best simple rule ({best['name'].lower()}) "
               f"by {usd(rec['net'] - best['net_after_recovery'])}.")
    st.caption('Who gets served depends on the margins, the penalties, the lost share and the '
               'strategic weight. See the Sensitivity tab before reading the allocation as a policy.')

with tabs[3]:
    st.subheader('Revenue at risk, kept apart from confirmed loss')
    st.caption('Packs at risk are those not delivered on their due date (oldest order first, '
               'each counted once). They split, with nothing counted twice, into packs '
               'recovered late inside the horizon, packs carried past day 74, and packs lost.')

    def risk_rows(result):
        out = []
        for s_, r in list(result['risk'].items()) + [('Total', result['risk_total'])]:
            out.append({'Segment': s_, 'Packs at risk': r['units_at_risk'],
                        'Recovered late': r['recovered_late'], 'Carried over': r['units_carried'],
                        'Lost': r['units_lost'], 'Revenue at risk': r['revenue_at_risk'],
                        'Recovered late ($)': r['revenue_recovered_late'],
                        'Carried over ($)': r['revenue_carried'],
                        'Confirmed revenue loss': r['revenue_lost'],
                        'Contribution lost': r['contribution_lost']})
        return pd.DataFrame(out).round(0)
    st.write('**With the recommended recovery**')
    ui.table(risk_rows(rec))
    st.write('**Without any recovery**')
    ui.table(risk_rows(disrupted))

with tabs[4]:
    st.subheader('Low, base and high: does the recommendation change?')
    st.caption('Each row re-solves the current disrupted state with one assumption moved. '
               '"Actions" are the recovery quantities; "allocation" is who gets served.')
    sens = S.sensitivity(disrupted_inputs)
    verdicts = S.sensitivity_verdicts(sens)
    st.dataframe(pd.DataFrame([dict(Assumption=a, Result=v) for a, v in verdicts.items()]),
                 hide_index=True, width='stretch')
    sdf = pd.DataFrame(sens)[['assumption', 'case', 'value', 'air', 'alt', 'repo', 'ot',
                              'ev', 'ind', 'grid', 'net']]
    sdf.columns = ['Assumption', 'Case', 'Value', 'Air kits', 'Alt kits', 'Repositioned',
                   'Overtime', 'EV', 'Industrial', 'Grid', 'Net value']
    ui.table(sdf, decimals=3)

with tabs[5]:
    st.subheader('Cumulative demand against cumulative supply')
    supply = S.supply_profile(rec, disrupted_inputs)
    cum_s, cum_d, chart = 0, 0, []
    dem_all = disrupted_inputs['demand']
    for d in C.HORIZON:
        cum_s += supply[d]
        cum_d += sum(dem_all[s_][d] for s_ in dem_all)
        chart.append(dict(Day=d, Demand=cum_d, Supply=cum_s))
    st.line_chart(pd.DataFrame(chart).set_index('Day'))
    st.subheader('The plan, day by day')
    ui.table(pd.DataFrame(rec['rows']))
    st.caption('Marginal value is the shadow price on the finished-goods balance: '
               'the ceiling on what to pay to expedite one pack to that day.')

with tabs[6]:
    st.subheader('Approval and override trail')
    action = (f"Air {rec['air_kits']:.0f} kits, alternate {rec['alt_kits']:.0f} kits, "
              f"reposition {rec['repo_packs']:.0f} packs, overtime {rec['overtime_packs']:.0f} packs")
    fp, _ = auditlog.fingerprint(disrupted_inputs)
    st.write(f'**Proposed:** {action}  ·  **Cost:** {usd(rec["recovery_cost"])}  ·  '
             f'**Inputs fingerprint:** `{fp}`')
    who = st.text_input('Approver name')
    reason = st.text_area('Override reason (only if overriding)', height=80)
    c1, c2 = st.columns(2)

    def record(status, why=''):
        return auditlog.append('abc', scenario_label, action, rec['recovery_cost'],
                               S.binding_constraints(rec, top=1), status, who.strip(),
                               disrupted_inputs, why)

    if c1.button('Approve', type='primary', width='stretch'):
        if not who.strip():
            st.warning('Enter an approver name first.')
        else:
            st.success(f'Approved and logged as {record("APPROVED")}.')
    if c2.button('Override', width='stretch'):
        if not who.strip() or not reason.strip():
            st.warning('An override needs both an approver and a reason.')
        else:
            st.warning(f'Override logged as {record("OVERRIDDEN", reason.strip())}.')
    st.dataframe(auditlog.read('abc'), hide_index=True, width='stretch')
    st.download_button('Download the decision record (CSV, with inputs)',
                       auditlog.csv_bytes('abc'), file_name='decision_record.csv')
    st.caption('The record is append-only: the database refuses edits and deletes. Each row '
               'keeps a copy of the inputs it was decided on. On Streamlit Community Cloud '
               'the disk is wiped when the app sleeps, so download the record after a session.')
    st.divider()
    st.download_button('Download the executive summary',
                       agent.draft_summary(scenario_label, baseline, disrupted, rec, bench,
                                           baseline_best if scenario else None),
                       file_name='abc_twin_summary.txt')
