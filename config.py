"""ABC Components digital twin - all assumptions in one place.

Source data   : Moetz, Quetschlich & Otto (2020), Mendeley Data, CC BY 4.0,
                doi.org/10.17632/pr3sdy5vp3.1  -- unchanged.
Extension layer: team assumptions, labelled illustrative, every one with a rationale.
One period = one day (20-day ocean transit sits inside the normal 20-45 day range).
Horizon days are numbered 1..14. The source numbers the same window 61..74; every
day here is that number minus 60, so the data still reconciles to the published set.
"""

HORIZON = list(range(1, 15))           # days 1..14  (source days 61..74)
FIRST, LAST = HORIZON[0], HORIZON[-1]

# ---------------------------------------------------------------- source data
COMPONENTS = ['C1', 'C2', 'C3']
BOM = {'C1': 10, 'C2': 6, 'C3': 4}      # units per battery pack

# component arrivals at the ABC plant: (day, {component: units})
COMPONENT_ARRIVALS = {
     1: {'C1': 930,  'C2': 558,  'C3': 372},    # opening stock   ->  93 packs
     6: {'C1': 9470, 'C2': 5682, 'C3': 3788},   # sailed 20d back -> 947 packs
    13: {'C1': 4220, 'C2': 2532, 'C3': 1688},   # sailed 20d back -> 422 packs
    20: {'C1': 4240, 'C2': 2544, 'C3': 1696},   # after horizon, cannot help
}

BUILD_CAPACITY = 294                    # packs per day, source capacity_at_arc
LEAD_BUILD_TO_STORE = 1
LEAD_STORE_TO_CUSTOMER = 1
LEAD_BUILD_TO_CUSTOMER = LEAD_BUILD_TO_STORE + LEAD_STORE_TO_CUSTOMER

# finished packs already in the pipeline: day they reach the customer
FINISHED_PIPELINE = {1: 52 + 200, 2: 159}

# EV demand, straight from the source demand + BOM tables
EV_DEMAND = {1: 52, 2: 293, 3: 159, 4: 709, 5: 76, 6: 64, 7: 384,
             8: 59, 9: 275, 10: 182, 11: 68, 12: 274, 13: 357, 14: 51}

# ------------------------------------------------------- extension layer
PACK_KWH = 60.0

SEGMENTS = {
    'EV': dict(
        label='EV car maker',
        price_per_kwh=104.0,            # BNEF 2026 survey: BEV packs
        margin=0.12,
        penalty_pct_per_day=0.0050,     # line-stop exposure, just-in-sequence
        tier1_minimum=1000,             # ring-fenced platform commitment, packs
        strategic_weight=0.0,           # governance weight per pack, NOT money (see below)
        lost_share=0.25,                # share of packs still open at day 14 that are lost
        why='Traction pack for a BEV platform, delivered just-in-sequence.',
    ),
    'IND': dict(
        label='Industrial buyer',
        price_per_kwh=117.0,            # BNEF 2026 survey: all-segment average
        margin=0.14,
        penalty_pct_per_day=0.0015,
        tier1_minimum=0,
        strategic_weight=0.0,
        lost_share=0.50,                # buys elsewhere if still short after the horizon
        why='Same cell stack in a commercial-vehicle variant. Pays more, tolerates days.',
    ),
    'GRID': dict(
        label='Grid storage',
        price_per_kwh=89.0,             # BNEF 2026 survey: stationary racks
        margin=0.10,
        penalty_pct_per_day=0.0005,
        tier1_minimum=0,
        strategic_weight=0.0,
        lost_share=0.10,                # project batches slip rather than cancel
        why='Stationary rack variant, no mobility duty cycle. Flexible dates.',
    ),
}

# Demand derivation rule, stated so it can be checked:
#   EV      = the source dataset's BEV demand, unchanged
#   IND     = 20% of EV horizon volume, spread evenly across the 14 days
#   GRID    = 12% of EV horizon volume, delivered in two project batches
IND_SHARE, GRID_SHARE = 0.20, 0.12
GRID_BATCH_DAYS = [8, 14]

# Contract tiers (Industry Partner, 13 Nov): 1 hard, 2 soft contractual,
# 3 strategic, 4 commercial. Tier 1 = tier1_minimum (escalated, never relaxed).
# Tier 2 = the delay penalty. Tier 3 = strategic_weight: a per-pack priority
# set by Supply Planning with Sales, added to the objective so a strategic
# account is served ahead of pure contribution. It is a governance input, not
# money, so it is EXCLUDED from every reported financial figure. Default 0:
# the team has not been given a value; the sensitivity run shows where it bites.
# Tier 4 = contribution, penalties and recovery cost in the objective.

# End of horizon. Packs still owed on day 14 do not vanish. Each segment loses
# lost_share of them outright (contribution forgone); the rest are carried to
# the next supply, the day-20 shipment, built and delivered by day 22, so they
# pay CARRY_DAYS more days of delay penalty. Without this, shorting a customer
# late in the horizon would look almost free.
TERMINAL_VALUATION = True
CARRY_DAYS = 8                  # day 14 -> day 22 (day-20 receipts + 2 days)

ESCALATION_PENALTY = 50_000.0   # per pack of tier-1 shortfall: forces escalation,
                                # never a quiet relaxation of the commitment

# ------------------------------------------------------ recovery options
OCEAN_FREIGHT_PER_PACK = 40.0   # illustrative baseline freight already in cost

RECOVERY = dict(
    air=dict(
        enabled=True,
        max_kits=600,               # what a charter can realistically lift
        lead_days=5,                # 3-7 days on major lanes, 2026 published rates
        premium_per_kit=280.0,      # 8x ocean on a $40 base = $320, less the $40 saved
        # C1 cell modules are lithium-ion (UN3480, Class 9 dangerous goods): by air
        # they move on cargo aircraft only, at no more than 30% state of charge
        # (IATA DGR, Packing Instruction 965). Legal but restricted capacity, so
        # max_kits is a charter assumption and the premium is stress-tested to 16x.
        label='Air-freight components (cargo aircraft, DG Class 9)',
    ),
    overtime=dict(
        enabled=True,
        extra_per_day=86,           # 294 -> 380 packs a day
        cost_per_pack=120.0,
        label='Overtime at ABC',
    ),
    reposition=dict(
        enabled=True,
        max_packs=120,              # safety stock held at the second regional DC
        lead_days=2,                # truck transfer to the ABC finished-goods store
        cost_per_pack=160.0,        # $60 transfer + $100 premium to rebuild that buffer
        label='Reposition stock from second DC',
    ),
    alternate=dict(
        enabled=True,
        max_kits=400,
        lead_days=4,
        premium_per_kit=450.0,
        qualified=True,
        label='Qualified alternate supplier',
    ),
)


def price(seg, segs=None, pack_kwh=None):
    g = (segs or SEGMENTS)[seg]
    return g['price_per_kwh'] * (pack_kwh or PACK_KWH)


def contribution(seg, segs=None, pack_kwh=None):
    return price(seg, segs, pack_kwh) * (segs or SEGMENTS)[seg]['margin']


def penalty_per_day(seg, segs=None, pack_kwh=None):
    return price(seg, segs, pack_kwh) * (segs or SEGMENTS)[seg]['penalty_pct_per_day']


def terminal_cost_per_pack(seg, segs=None, pack_kwh=None):
    """What one pack still owed on the last day costs after the horizon."""
    if not TERMINAL_VALUATION:
        return 0.0
    g = (segs or SEGMENTS)[seg]
    return (g['lost_share'] * contribution(seg, segs, pack_kwh)
            + (1 - g['lost_share']) * penalty_per_day(seg, segs, pack_kwh) * CARRY_DAYS)


def demand_table():
    """Returns {segment: {day: packs}} under the stated derivation rule."""
    ev_total = sum(EV_DEMAND.values())
    out = {'EV': dict(EV_DEMAND)}

    ind_total = round(ev_total * IND_SHARE)
    per_day, rem = divmod(ind_total, len(HORIZON))
    out['IND'] = {d: per_day + (1 if i < rem else 0) for i, d in enumerate(HORIZON)}

    grid_total = round(ev_total * GRID_SHARE)
    half, rem2 = divmod(grid_total, len(GRID_BATCH_DAYS))
    out['GRID'] = {d: 0 for d in HORIZON}
    for i, d in enumerate(GRID_BATCH_DAYS):
        out['GRID'][d] = half + (rem2 if i == 0 else 0)
    return out
