"""Ask the twin - a conversation, not a question box.

Indira's brief, 23 December: greet the planner, list today's issues, let them drill
in, show primary and secondary alternatives with benefit and risk, "instead of just
giving big, big tables".

How it stays honest while being conversational:
  * the model sees the running conversation and a FACTS block
  * FACTS only ever contains numbers an engine solve produced
  * every reply is scanned, and one quoting a figure the engine did not produce is
    replaced by a plain summary (agent_llm.narrate)
  * with no model installed the page still answers, from templates
"""
import csv
import json
import os

import streamlit as st

import agent_llm
import config as C
import engine
import llm
import scenarios as S

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
MAX_TURNS = 8          # keep the context inside a small model's window

st.title('Ask the twin')
name, up = llm.status()
st.caption(f"Model: {name} - {'connected' if up else 'not running, so replies come '
                              'from templates'}")


# ----------------------------------------------------------------- issues
@st.cache_data(show_spinner=False)
def todays_issues():
    out = []
    try:
        import detect
        days, errs, flags, results, det = detect.run(verbose=False)
        if flags and flags[-1]:
            out.append({'id': 'INT1', 'where': 'our own data',
                        'what': f'Day {days[-1]} does not look normal',
                        'detail': 'Reconstruction error above the 3-sigma threshold.',
                        'scenario': {'kind': 'shipment_delay', 'from_day': 6, 'to_day': 12}})
    except Exception:
        pass
    path = os.path.join(DATA, 'external_signals.csv')
    if os.path.exists(path):
        with open(path, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        for i, r in enumerate(rows[:3], 1):
            try:
                sev = float(r.get('severity') or 0)
            except Exception:
                sev = 0
            slip = 4 if sev < 0.34 else (8 if sev < 0.67 else 14)
            out.append({'id': f'EXT{i}', 'where': f"outside: {r.get('system', 'source')}",
                        'what': r.get('description') or r.get('type', 'signal'),
                        'detail': f"scope {r.get('scope', '-')}, confidence "
                                  f"{r.get('confidence', '-')}",
                        'hypothesis': f'if this delays our inbound lane by {slip} days',
                        'scenario': {'kind': 'shipment_delay', 'from_day': 6,
                                     'to_day': min(C.LAST + 10, 6 + slip)}})
    if not any(i.get('scenario') for i in out):
        out.append({'id': 'DEMO', 'where': 'example',
                    'what': 'A shipment due day 6 is held and now arrives day 12',
                    'detail': 'Shown so the page works before live signals are wired in.',
                    'scenario': {'kind': 'shipment_delay', 'from_day': 6, 'to_day': 12}})
    return out


ISSUES = todays_issues()
BY_ID = {i['id']: i for i in ISSUES}


@st.cache_data(show_spinner=False)
def solve(issue_id):
    """Every number the twin knows about one issue. The only source of figures."""
    sc = BY_ID[issue_id]['scenario']
    base = engine.base_inputs()
    work = engine.apply_disruption(base, 'shipment_delay',
                                   from_day=sc['from_day'], to_day=sc['to_day'])
    b = engine.optimise(base, use=(), label='baseline')
    d = engine.optimise(work, use=(), label='no action')
    r = engine.optimise(work, use=engine.ALL_OPTIONS, label='recovered')
    rows = sorted(S.option_comparison(work), key=lambda o: -o['net'])
    return {
        'issue': issue_id,
        'what_happened': BY_ID[issue_id]['what'],
        'assumption': BY_ID[issue_id].get('hypothesis', 'measured in our own data'),
        'packs_normally': round(b['delivered_total']),
        'packs_if_we_do_nothing': round(d['delivered_total']),
        'packs_with_recommended_actions': round(r['delivered_total']),
        'recovery_spend': round(r['recovery_cost']),
        'recovery_value': round(r['net'] - d['net']),
        'binding_constraint': S.binding_constraints(r, top=1),
        'every_option_best_first': [
            {'option': o['option'], 'packs': round(o['delivered']),
             'spend': round(o['recovery_cost']), 'net': round(o['net']),
             'tier1_shortfall': round(o['tier1_shortfall'])} for o in rows],
    }


# ------------------------------------------------------------ conversation
if 'chat' not in st.session_state:
    lines = ["Hello. Here is what I have noticed today."]
    for it in ISSUES:
        hyp = f" Not in our numbers yet, so I price it as a what-if: {it['hypothesis']}." \
            if it.get('hypothesis') else ''
        lines.append(f"**{it['id']}** - {it['what']}  \n*{it['where']}. "
                     f"{it['detail']}.{hyp}*")
    lines.append('Ask me about any of them, or just ask what I can do.')
    st.session_state.chat = [{'role': 'assistant', 'content': '\n\n'.join(lines)}]
    st.session_state.facts = {}

for m in st.session_state.chat:
    with st.chat_message(m['role']):
        st.markdown(m['content'])


def which_issue(text):
    """Which issue is this about? Explicit id wins; otherwise the last one discussed."""
    t = (text or '').lower()
    for iid in BY_ID:
        if iid.lower() in t:
            return iid
    if st.session_state.facts:
        return list(st.session_state.facts)[-1]
    return None


NEED_NUMBERS = ('cost', 'impact', 'option', 'alternative', 'how much', 'worth',
                'spend', 'recover', 'risk', 'benefit', 'what if', 'short', 'packs',
                'do about', 'happens', 'compare')

SYSTEM = (
    'You are the assistant inside a supply chain digital twin, talking to a planner. '
    'Be conversational and brief - two or three sentences unless asked for more. '
    'You are given FACTS produced by an optimisation engine. Use ONLY numbers that '
    'appear in FACTS. Never calculate, estimate or invent a figure. If the planner '
    'asks something FACTS does not cover, say so plainly and tell them what you can '
    'answer instead. British English. No headings.'
)


def reply(question):
    iid = which_issue(question)
    q = question.lower()
    wants = any(w in q for w in NEED_NUMBERS)

    if iid and wants and iid not in st.session_state.facts:
        with st.spinner(f'Solving {iid}...'):
            st.session_state.facts[iid] = solve(iid)

    facts = st.session_state.facts
    if not facts:
        tmpl = ("I can tell you what any of today's issues would cost, what the "
                "options are, and what each one is worth. Ask about one by its id, "
                "for example \"what does EXT3 cost us?\".")
    else:
        f = facts[iid] if iid in facts else list(facts.values())[-1]
        tmpl = (f"Doing nothing on {f['issue']} delivers {f['packs_if_we_do_nothing']:,} "
                f"packs against {f['packs_normally']:,} normally. The recommended "
                f"actions reach {f['packs_with_recommended_actions']:,} for "
                f"{f['recovery_spend']:,} of spend. What is stopping us: "
                f"{f['binding_constraint']}.")

    history = st.session_state.chat[-MAX_TURNS:]
    convo = '\n'.join(f"{m['role']}: {m['content'][:400]}" for m in history)
    prompt = (f'FACTS (the only numbers you may use):\n'
              f'{json.dumps(facts, indent=1, default=str)}\n\n'
              f'Today\'s issues: {[i["id"] + " - " + i["what"] for i in ISSUES]}\n\n'
              f'CONVERSATION SO FAR:\n{convo}\n\n'
              f'The planner now says: "{question}"\n\nReply to them.')
    return agent_llm.narrate(facts or {'issues': len(ISSUES)}, prompt, tmpl)


q = st.chat_input("Ask about today's issues")
if q:
    st.session_state.chat.append({'role': 'user', 'content': q})
    with st.chat_message('user'):
        st.markdown(q)
    with st.chat_message('assistant'):
        text, src = reply(q)
        st.markdown(text)
        st.caption(f'Written by: {src}. Every figure comes from an engine solve.')
    st.session_state.chat.append({'role': 'assistant', 'content': text})

if st.session_state.get('facts'):
    with st.expander('The engine facts behind this conversation'):
        st.json(st.session_state.facts)
