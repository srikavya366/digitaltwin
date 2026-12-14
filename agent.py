"""The agentic layer.

Deliberately bounded. Per the Industry Partner's direction of 13 November,
the deterministic engine owns feasibility, allocation and every financial
number. This module may only:

  * turn an incoming alert into a structured scenario           (intake)
  * explain, in words, what the engine already computed         (explanation)
  * decide who must approve, from stated policy thresholds      (routing)
  * draft an executive summary                                   (drafting)

It never computes a quantity, never chooses an allocation, and never
executes an action. Every number it prints is read from the engine's output.
"""
import re
import config as C
import scenarios as S

# Policy thresholds for approval routing. Stated, not inferred.
AUTO_APPROVE_BELOW = 10_000.0
FINANCE_REVIEW_ABOVE = 50_000.0
EXEC_APPROVAL_ABOVE = 250_000.0


# ----------------------------------------------------------------- intake
def parse_alert(text):
    """Turn a free-text alert into a structured scenario.

    Keyword matching, deliberately simple and inspectable. A language model
    would do this better and is the obvious place to swap one in, but the
    structured output it must produce is exactly this dict - so the engine
    is never exposed to free text.
    """
    t = (text or '').lower()
    words = set(re.findall(r"[a-z]+", t))
    has = lambda *ws: any(w in words for w in ws)
    phrase = lambda *ps: any(p in t for p in ps)
    days = []
    for a, b in re.findall(r'\bdays?\s*(\d{1,3})\b(?:\s*(?:to|-|through|until)\s*(?:day\s*)?(\d{1,3})\b)?', t):
        days.append(int(a))
        if b:
            days.append(int(b))
    nums = [int(n) for n in re.findall(r'\b(\d{1,3})\s*(?:day|days)\b', t)]

    # Quality first: "quality hold", "rejected at inspection" are lost material,
    # not late material, even when the alert also says "hold".
    quality = has('quality', 'reject', 'rejected', 'rejection', 'scrap', 'scrapped',
                  'contaminated', 'defective', 'nonconforming', 'inspection')
    shortage = has('shortage', 'short', 'shortfall') or phrase('short ship')
    if quality or shortage:
        day = days[0] if days else 66
        comp = 'C1'
        for c in C.COMPONENTS:
            if re.search(rf'\b{c.lower()}\b', t):
                comp = c
        sev = 0.50
        pct = re.findall(r'(\d{1,3})\s*%', t)
        if pct:
            sev = min(1.0, int(pct[0]) / 100)
        why = 'quality rejection' if quality else 'short shipment'
        return dict(kind='material_shortage', day=day, component=comp,
                    severity=sev,
                    reading=f'{why}: {comp} receipt on day {day} down {int(sev*100)}%')

    if has('hold', 'held', 'customs', 'licence', 'license', 'delay', 'delayed',
           'delays', 'stuck', 'port', 'blocked', 'detained', 'congestion'):
        frm = days[0] if days else 66
        words = dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7,
                     eight=8, nine=9, ten=10, eleven=11, twelve=12, fourteen=14)
        nums += [words[w] for w in re.findall(
            r'\b(' + '|'.join(words) + r')\s+(?:day|days)\b', t)]
        if len(days) > 1:
            to = days[1]
        elif nums:
            to = frm + nums[0]
        else:
            to = frm + 6
        return dict(kind='shipment_delay', from_day=frm, to_day=to,
                    reading=f'shipment due day {frm} now arriving day {to}')

    if has('breakdown', 'outage', 'capacity', 'maintenance', 'strike',
           'downtime', 'fire', 'flood') or phrase('line down'):
        start = days[0] if days else C.FIRST
        end = days[1] if len(days) > 1 else start + 2
        sev = 0.30
        pct = re.findall(r'(\d{1,3})\s*%', t)
        if pct:
            sev = min(1.0, int(pct[0]) / 100)
        return dict(kind='capacity_cut', start=start, end=end, severity=sev,
                    reading=f'capacity down {int(sev*100)}% on days {start} to {end}')

    return None


# ------------------------------------------------------------ explanation
def _money(x):
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def explain(baseline, disrupted, recommended, options, bench_rows, baseline_best=None):
    """Plain-language reading of results the engine has already produced.

    Every figure and every claim below is read from an engine result: the
    delivered totals, the costs, the revenue-at-risk split and the shadow
    prices. Nothing is computed beyond differences of engine outputs.
    """
    out = []
    demanded = sum(disrupted['demanded'].values())
    lost = baseline['delivered_total'] - disrupted['delivered_total']
    out.append(
        f"Before anything goes wrong the network is already short: "
        f"{baseline['delivered_total']:,.0f} packs can reach customers against "
        f"{demanded:,.0f} demanded ({baseline['delivered_total']/demanded:.0%}). "
        f"That structural shortfall comes from the source data and is reported "
        f"separately from the disruption.")
    if lost > 0.5:
        out.append(
            f"Without action, this disruption costs a further {lost:,.0f} packs: deliveries "
            f"fall from {baseline['delivered_total']:,.0f} to {disrupted['delivered_total']:,.0f}.")
    elif disrupted.get('note') not in (None, 'baseline') and \
            abs(disrupted['net'] - baseline['net']) > 0.5:
        out.append(
            f"This disruption does not reduce volume inside the horizon, but it delays it: "
            f"net value moves by {_money(disrupted['net'] - baseline['net'])}.")

    short = sum(disrupted['tier1_shortfall'].values())
    if short > 0.5:
        out.append(
            f"It breaches a ring-fenced commitment by {short:,.0f} packs. That is a tier-1 "
            f"constraint, so this is escalated rather than absorbed. The commitment has not "
            f"been relaxed in the plan.")

    acts = []
    if recommended['air_kits'] > 0:
        acts.append(f"air-freight {recommended['air_kits']:,.0f} component kits")
    if recommended['alt_kits'] > 0:
        acts.append(f"draw {recommended['alt_kits']:,.0f} kits from the qualified alternate supplier")
    if recommended.get('repo_packs', 0) > 0:
        acts.append(f"reposition {recommended['repo_packs']:,.0f} packs from the second DC")
    if recommended['overtime_packs'] > 0:
        acts.append(f"run {recommended['overtime_packs']:,.0f} packs of overtime")
    if acts:
        out.append("Recommended: " + ", ".join(acts) +
                   f", at a recovery cost of ${recommended['recovery_cost']:,.0f}. "
                   f"That brings delivery to {recommended['delivered_total']:,.0f} packs.")
    else:
        out.append("No recovery option improves on doing nothing under the current assumptions.")

    rt = recommended['risk_total']
    out.append(
        f"Revenue at risk is {_money(rt['revenue_at_risk'])} (packs not delivered on their due date). "
        f"Of that, {_money(rt['revenue_recovered_late'])} is delivered late inside the horizon, "
        f"{_money(rt['revenue_carried'])} is carried past day {max(r['day'] for r in recommended['rows'])}, "
        f"and {_money(rt['revenue_lost'])} is confirmed lost "
        f"({_money(rt['contribution_lost'])} of contribution).")

    if baseline_best is not None:
        out.append(
            f"After recovery the disruption still costs {_money(baseline_best['net'] - recommended['net'])} "
            f"of net value against the best plan with no disruption, "
            f"so that is the figure attributable to this event.")

    out.append(f"The binding constraint is {S.binding_constraints(recommended, top=1)}.")
    capdays = recommended.get('capacity_binding_days', [])
    if capdays:
        out.append(f"Build capacity also binds on day{'s' if len(capdays) > 1 else ''} "
                   f"{', '.join(map(str, capdays))}: material arrives faster than the plant "
                   f"can build it then, which is why overtime adds value.")
    else:
        out.append("Build capacity does not bind anywhere in this plan, so extra build "
                   "hours alone would change nothing.")

    rejected = [o for o in options if o['tier1_shortfall'] > 0.5 and o['option'] != 'Do nothing']
    if rejected:
        out.append("Not acceptable on their own, because they leave the tier-1 commitment unmet: " +
                   ", ".join(o['option'] for o in rejected) + ".")

    if bench_rows:
        best = max(bench_rows, key=lambda r: r['net_after_recovery'])
        out.append(
            f"On the same supply, this allocation is worth "
            f"{_money(recommended['net'] - best['net_after_recovery'])} more than the best "
            f"simple rule ({best['name'].lower()}).")
    return out


# --------------------------------------------------------------- routing
def route_approval(recommended):
    """Who must sign, from stated thresholds. The agent routes; it never approves."""
    cost = recommended['recovery_cost']
    breach = sum(recommended['tier1_shortfall'].values()) > 0.5
    approvers = ['Supply planning']
    if cost > FINANCE_REVIEW_ABOVE:
        approvers += ['Finance', 'Sales']
    if cost > EXEC_APPROVAL_ABOVE or breach:
        approvers += ['Senior leadership']
    if breach:
        approvers += ['Legal and commercial']
    if recommended['air_kits'] > 0:
        approvers += ['Logistics']
    if recommended['alt_kits'] > 0:
        approvers += ['Procurement', 'Quality and engineering']
    if recommended.get('repo_packs', 0) > 0:
        approvers += ['Logistics', 'Sales']     # the moved stock was someone's buffer

    eligible = cost < AUTO_APPROVE_BELOW and not breach
    return dict(
        approvers=sorted(set(approvers)),
        auto_approval_eligible=eligible,
        note=('Flagged as eligible for policy-based auto-approval. '
              'Not executed: the prototype keeps a human in the loop.'
              if eligible else
              'Above the auto-approval threshold. Human approval required before execution.'),
        status='PROPOSED',
    )


# --------------------------------------------------------------- drafting
def draft_summary(scenario_label, baseline, disrupted, recommended, bench_rows,
                  baseline_best=None):
    lines = explain(baseline, disrupted, recommended, [], bench_rows, baseline_best)
    net = recommended['net']
    routing = route_approval(recommended)
    return (
        f"SCENARIO: {scenario_label}\n\n"
        + "\n\n".join(lines)
        + f"\n\nNet value of the recommended plan: ${net:,.0f}."
        + f"\nApproval required from: {', '.join(routing['approvers'])}."
        + f"\nStatus: {routing['status']}. {routing['note']}"
    )
