"""Ask the twin: a conversational front door to the engine.

Indira's brief, 23 December: greet the planner, list today's issues from internal
and external signals, let them drill into one, and show the impact with primary and
secondary alternatives and the benefit and risk of each - "instead of just giving
big, big tables".

How it works, and why it is safe to show:
  * the model only ROUTES (free text -> one of five actions) and NARRATES
  * every number comes from an engine solve, and agent_llm.narrate discards any
    reply quoting a figure the engine did not produce
  * with no model installed the page still works, routed by keywords
"""
import csv
import os

import streamlit as st

import agent
import agent_llm
import config as C
import engine
import llm
import scenarios as S

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')

st.title('Ask the twin')

name, up = llm.status()
st.caption(f"Model: {name} - {'connected' if up else 'not running, so answers are '
                              'routed by keyword and written from templates'}")

# ----------------------------------------------------------------- issues
@st.cache_data(show_spinner=False)
def todays_issues():
    """What the twin noticed, from its own data and from outside."""
    out = []
    try:
        import detect
        days, errs, flags, results, det = detect.run(verbose=False)
        if flags and flags[-1]:
            out.append({'id': 'INT1', 'where': 'internal detector',
                        'what': f'Day {days[-1]} does not look normal',
                        'detail': 'Reconstruction error above the 3-sigma threshold.',
                        'scenario': {'kind': 'shipment_delay', 'from_day': 6, 'to_day': 12,
                                     'reading': 'shipment due day 6 now arriving day 12'}})
    except Exception:
        pass
    path = os.path.join(DATA, 'external_signals.csv')
    if os.path.exists(path):
        with open(path, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        for i, r in enumerate(rows[:3], 1):
            # An external signal has not touched our data yet, so there is nothing
            # measured to show. What a planner actually wants is "what would it cost
            # us if it did?" - so each signal carries a clearly-labelled hypothesis
            # the engine can price. This is Ms Dhulipala's tsunami example: news in,
            # affected lane and new arrival date out.
            try:
                sev = float(r.get('severity') or 0)
            except Exception:
                sev = 0
            slip = 4 if sev < 0.34 else (8 if sev < 0.67 else 14)
            out.append({'id': f'EXT{i}', 'where': f"external: {r.get('system','source')}",
                        'what': r.get('description') or r.get('type', 'signal'),
                        'detail': f"scope {r.get('scope','-')}, confidence "
                                  f"{r.get('confidence','-')}",
                        'hypothesis': f'if this delays our inbound lane by {slip} days',
                        'scenario': {'kind': 'shipment_delay', 'from_day': 6,
                                     'to_day': min(C.LAST + 10, 6 + slip),
                                     'reading': f'shipment due day 6 arriving day '
                                                f'{min(C.LAST + 10, 6 + slip)}'}})
    if not any(i.get('scenario') for i in out):
        out.append({'id': 'DEMO', 'where': 'example',
                    'what': 'A shipment due day 6 is held and now arrives day 12',
                    'detail': 'Shown so the page is usable before live signals are wired in.',
                    'scenario': {'kind': 'shipment_delay', 'from_day': 6, 'to_day': 12,
                                 'reading': 'shipment due day 6 now arriving day 12'}})
    return out


ISSUES = todays_issues()

st.subheader("Today's issues")
for it in ISSUES:
    hyp = f" Not in our numbers yet - priced as a what-if: {it['hypothesis']}." \
        if it.get('hypothesis') else ''
    st.markdown(f"**{it['id']}** - {it['what']}  \n"
                f"<span style='color:gray'>{it['where']}. {it['detail']}.{hyp}</span>",
                unsafe_allow_html=True)

# ------------------------------------------------------------------ solve
@st.cache_data(show_spinner=False)
def assess(scenario):
    """Everything the engine knows about one issue. The only source of numbers."""
    base = engine.base_inputs()
    work = base
    if scenario and scenario.get('kind') == 'shipment_delay':
        work = engine.apply_disruption(base, 'shipment_delay',
                                       from_day=scenario['from_day'],
                                       to_day=scenario['to_day'])
    elif scenario and scenario.get('kind') == 'capacity_cut':
        work = engine.apply_disruption(base, 'capacity_cut', start=scenario['start'],
                                       end=scenario['end'], severity=scenario['severity'])
    elif scenario and scenario.get('kind') == 'material_shortage':
        work = engine.apply_disruption(base, 'material_shortage', day=scenario['day'],
                                       component=scenario['component'],
                                       severity=scenario['severity'])
    b = engine.optimise(base, use=(), label='baseline')
    d = engine.optimise(work, use=(), label='no action')
    r = engine.optimise(work, use=engine.ALL_OPTIONS, label='recovered')
    opts = S.option_comparison(work)
    return b, d, r, opts


def impact_facts(b, d, r):
    return {
        'baseline_packs': round(b['delivered_total']),
        'no_action_packs': round(d['delivered_total']),
        'recovered_packs': round(r['delivered_total']),
        'packs_lost_if_nothing_done': round(b['delivered_total'] - d['delivered_total']),
        'packs_won_back': round(r['delivered_total'] - d['delivered_total']),
        'recovery_spend': round(r['recovery_cost']),
        'recovery_value': round(r['net'] - d['net']),
        'net_with_recovery': round(r['net']),
        'binding_constraint': S.binding_constraints(r, top=1),
    }


def answer_impact(issue):
    b, d, r, opts = assess(issue['scenario'])
    f = impact_facts(b, d, r)
    tmpl = (f"Doing nothing delivers {f['no_action_packs']:,} packs against "
            f"{f['baseline_packs']:,} normally. The recommended actions reach "
            f"{f['recovered_packs']:,}, winning back {f['packs_won_back']:,} packs "
            f"for {f['recovery_spend']:,} of spend, worth {f['recovery_value']:,} overall. "
            f"What is stopping us: {f['binding_constraint']}.")
    text, src = agent_llm.narrate(
        f, 'Explain to a planner what this disruption costs and what the recommended '
           'recovery is worth. End with what is currently the binding constraint.', tmpl)
    return text, src, f


def answer_options(issue):
    b, d, r, opts = assess(issue['scenario'])
    ranked = sorted(opts, key=lambda o: -o['net'])
    rows = [{'option': o['option'], 'packs_delivered': round(o['delivered']),
             'spend': round(o['recovery_cost']), 'net_value': round(o['net']),
             'tier1_shortfall': round(o['tier1_shortfall'])} for o in ranked[:3]]
    facts = {'options_best_first': rows,
             'doing_nothing_packs': round(next((o['delivered'] for o in opts
                                                if o['option'] == 'Do nothing'), 0))}
    if rows:
        lines = []
        for i, o in enumerate(rows):
            tag = ('**Primary**', '**Secondary**', 'Third')[min(i, 2)]
            lines.append(f"{tag}: {o['option']} - delivers {o['packs_delivered']:,} packs "
                         f"for {o['spend']:,}, net {o['net_value']:,}, "
                         f"tier-1 shortfall {o['tier1_shortfall']:,}")
        tmpl = '\n\n'.join(lines)
    else:
        tmpl = ('The engine evaluated every combination of levers; the recommended set is '
                'already applied in the impact above.')
    text, src = agent_llm.narrate(
        facts, 'Present the primary and secondary alternatives for this disruption. For '
               'each give the benefit and the risk in one short sentence. Separate '
               'short-term actions from longer-term ones.', tmpl)
    return text, src, facts


# ------------------------------------------------------------------ route
ACTIONS = ('impact', 'options', 'list', 'other')
SCHEMA = {'type': 'object',
          'properties': {'action': {'type': 'string', 'enum': list(ACTIONS)},
                         'issue_id': {'type': 'string'}},
          'required': ['action']}


def route(question):
    """Free text -> (action, issue_id). Keywords when no model is running."""
    ids = [i['id'] for i in ISSUES]
    q = (question or '').lower()
    guess = next((i for i in ids if i.lower() in q), ids[0] if ids else None)
    if llm.available():
        data = llm.complete_json(
            f'Issues today: {ids}\n\nThe planner asked: "{question}"\n\n'
            'Choose one action:\n'
            '  impact  - what a disruption costs and what recovery is worth\n'
            '  options - the alternatives available, with benefit and risk\n'
            '  list    - just list the issues again\n'
            '  other   - anything else\n'
            'Also give issue_id, one of the ids above.',
            system='You route planner questions. Reply with JSON only.',
            schema=SCHEMA, required=('action',))
        if data and data.get('action') in ACTIONS:
            iid = data.get('issue_id')
            return data['action'], (iid if iid in ids else guess)
    if any(w in q for w in ('option', 'alternative', 'instead', 'choice', 'what can')):
        return 'options', guess
    if any(w in q for w in ('list', 'today', 'what is wrong', 'issues')):
        return 'list', guess
    return 'impact', guess


st.divider()
st.subheader('Ask')
st.caption('For example: "what does EXT1 cost us?" or "what are my options?"')
q = st.text_input('Your question', key='q',
                  placeholder='What is the impact of the first issue?')

if q:
    action, iid = route(q)
    issue = next((i for i in ISSUES if i['id'] == iid), ISSUES[0])
    if action == 'list':
        st.write('The issues are listed above. Ask about one by its id.')
    else:
        if issue.get('hypothesis'):
            st.warning(f"{issue['id']} has not moved our own numbers yet. The figures "
                       f"below price a what-if: {issue['hypothesis']}. A person decides "
                       "whether that is the right assumption.")
        with st.spinner('Solving...'):
            fn = answer_options if action == 'options' else answer_impact
            text, src, facts = fn(issue)
        st.markdown(text)
        st.caption(f'Written by: {src}. Every figure comes from the engine solve.')
        with st.expander('The engine facts behind this answer'):
            st.json(facts)
