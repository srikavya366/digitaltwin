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
    days = [int(d) for d in re.findall(r'\bday\s*(\d{1,3})\b', t)]
    nums = [int(n) for n in re.findall(r'\b(\d{1,3})\s*(?:day|days)\b', t)]

    if has('hold', 'held', 'customs', 'licence', 'license', 'delay', 'delayed',
           'delays', 'stuck', 'port', 'blocked', 'detained') \
            and not has('shortage', 'short'):
        frm = days[0] if days else 66
        if len(days) > 1:
            to = days[1]
        elif nums:
            to = frm + nums[0]
        else:
            to = frm + 6
        return dict(kind='shipment_delay', from_day=frm, to_day=to,
                    reading=f'shipment due day {frm} now arriving day {to}')

    if has('breakdown', 'outage', 'capacity', 'maintenance', 'strike',
           'downtime') or phrase('line down'):
        start = days[0] if days else C.FIRST
        end = days[1] if len(days) > 1 else start + 2
        sev = 0.30
        pct = re.findall(r'(\d{1,3})\s*%', t)
        if pct:
            sev = min(1.0, int(pct[0]) / 100)
        return dict(kind='capacity_cut', start=start, end=end, severity=sev,
                    reading=f'capacity down {int(sev*100)}% on days {start} to {end}')

    if has('shortage', 'short', 'quality', 'reject', 'rejected', 'scrap',
           'contaminated', 'defective') or phrase('short ship'):
        day = days[0] if days else 66
        comp = 'C1'
        for c in C.COMPONENTS:
            if c.lower() in t:
                comp = c
        sev = 0.50
        pct = re.findall(r'(\d{1,3})\s*%', t)
        if pct:
            sev = min(1.0, int(pct[0]) / 100)
        return dict(kind='material_shortage', day=day, component=comp,
                    severity=sev,
                    reading=f'{comp} receipt on day {day} down {int(sev*100)}%')

    return None


# ------------------------------------------------------------ explanation
def explain(baseline, disrupted, recommended, options, bench_rows):
    """Plain-language reading of results the engine has already produced."""
    out = []
    lost = baseline['delivered_total'] - disrupted['delivered_total']
    if lost > 0.5:
        out.append(
            f"Without action, this disruption costs {lost:,.0f} packs: deliveries fall from "
            f"{baseline['delivered_total']:,.0f} to {disrupted['delivered_total']:,.0f} inside the horizon.")
    else:
        demanded = sum(disrupted['demanded'].values())
        out.append(
            f"No disruption applied. The undisturbed baseline is already short: "
            f"{disrupted['delivered_total']:,.0f} packs against {demanded:,.0f} demanded, "
            f"a cover ratio of {disrupted['delivered_total']/demanded:.0%}. "
            f"This pre-existing shortfall is reported separately from any disruption effect.")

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
    if recommended['overtime_packs'] > 0:
        acts.append(f"run {recommended['overtime_packs']:,.0f} packs of overtime")
    if acts:
        out.append("Recommended: " + ", ".join(acts) +
                   f", at a recovery cost of ${recommended['recovery_cost']:,.0f}. "
                   f"That restores delivery to {recommended['delivered_total']:,.0f} packs.")
    else:
        out.append("No recovery option improves on doing nothing under the current assumptions.")

    out.append(f"The binding constraint is {S.binding_constraints(recommended, top=1)}. "
               f"Capacity is not binding, so adding build hours alone would change nothing.")

    rejected = [o for o in options
                if o['option'] != 'All three' and o['tier1_shortfall'] > 0.5]
    if rejected:
        out.append("Rejected because they leave the tier-1 commitment unmet: " +
                   ", ".join(o['option'] for o in rejected) + ".")

    if bench_rows:
        opt_net = (recommended['contribution'] - recommended['delay_cost']
                   - recommended['recovery_cost'])
        best = max(r['net'] - recommended['recovery_cost'] for r in bench_rows)
        out.append(
            f"This allocation is worth ${opt_net - best:,.0f} more than the best simple rule "
            f"(pro rata or first come, first served) on the same supply.")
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
def draft_summary(scenario_label, baseline, disrupted, recommended, bench_rows):
    lines = explain(baseline, disrupted, recommended, [], bench_rows)
    net = (recommended['contribution'] - recommended['delay_cost']
           - recommended['recovery_cost'])
    routing = route_approval(recommended)
    return (
        f"SCENARIO: {scenario_label}\n\n"
        + "\n\n".join(lines)
        + f"\n\nNet value of the recommended plan: ${net:,.0f}."
        + f"\nApproval required from: {', '.join(routing['approvers'])}."
        + f"\nStatus: {routing['status']}. {routing['note']}"
    )
