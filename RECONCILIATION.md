# How the source dataset was read, and what is still open

Team 13 | IIM Udaipur GSCM 2026-27 | Industry partner: Infosys

The Industry Partner asked for outstanding reconciliation issues, their impact,
and a plan to close them. Four questions about the source dataset had to be
settled before the baseline could be trusted. All four are now closed. Each was
a choice that could have gone the other way, so each is recorded here with the
reading taken and what a different reading would have done.

Source: Moetz, Quetschlich & Otto (2020), Mendeley Data, CC BY 4.0,
doi.org/10.17632/pr3sdy5vp3.1, with the model formulation in Quetschlich, Moetz
& Otto (2021), *European Journal of Operational Research* 290(1), 144-158.

## 1. Flows already in transit: departure day or arrival day?

**Read as:** arrival day at the destination. The 52 packs standing at the
customer and the 200 in transit to it are both available on day 61; the 159
still moving from the plant lands on day 62. Nothing in transit is counted at
the point it left.

**If read the other way:** those quantities would appear one to two days later
than they do. Total volume over the horizon would be unchanged, but on-time
delivery in the first three days would fall, because day-63 cumulative supply
(504 packs) would no longer exactly meet day-63 cumulative demand (504 packs).

**Why this reading:** the source records in-transit flows against the period
they complete, and reading them as departures would double-count them at both
ends of the lane.

## 2. Opening inventory: a prior balance or a day-61 arrival?

**Read as:** an arrival on the first day of the horizon. Component stock of
930 / 558 / 372 enters on day 61 with no prior balance carried in. Closing stock
is measured at end of day, after arrivals, production, consumption and dispatch.

**If read the other way:** no change to any result. Nothing is consumed before
day 61, so a prior balance and a day-61 arrival are equivalent.

**Why this reading:** it keeps one convention for everything entering the
network, so the day-61 row reads the same way as every other row.

## 3. The bill of materials contains a self-reference. Apply it?

**Read as:** excluded. The recipe is applied only across the three component
rows, 10 + 6 + 4 per pack. The row in which the finished pack references itself
is not applied.

**If read the other way:** every pack would consume a pack to be built. The
material balance becomes circular and the model does not solve.

**Why this reading:** it is the only reading that produces a feasible network.
The self-reference is an artefact of how the source table encodes the finished
good, not a real requirement.

## 4. Flow limits: upper bounds or fixed quantities?

**Read as:** upper bounds. Production is constrained as
*build <= capacity + overtime* in each period, and is never forced to a level.

**If read the other way:** the plant would be required to build 294 packs a day
whether or not components existed, which would create inventory from nothing and
break conservation. The conservation checks in `validate.py` would fail.

**Why this reading:** a capacity figure states what a resource can do, not what
it must do.

## Verification

With these four readings, the engine reproduces the published figures exactly:

| Measure | Published | Model |
|---|---|---|
| Packs supplied | 1,451 | 1,451 |
| Never delivered inside the horizon | 1,552 | 1,552 |
| Short on their due date | 2,499 | 2,499 |
| Backlog unit-days | 11,487 | 11,487 |
| Delivered on the due date | 504 | 504 |
| Packs built | 1,462 | 1,462 |

Three independent implementations agree: the deterministic simulator, the ABC
optimiser, and the generic network engine. `run_all.py` checks all six figures
on every run, alongside 11 conservation checks and a hand-worked example.

## No reconciliation issues remain open

Nothing about the source data is unresolved. The structural shortfall is not a
reconciliation problem: the network genuinely covers 37% of demand before any
disruption, and that is reported separately from any disruption effect rather
than adjusted away.

## What is still open, and the plan to close it

These are extension-layer values, not source data. All are labelled illustrative
in the assumptions register and all are tested across low, base and high.

| Open item | Current value | How it closes |
|---|---|---|
| Period unit | 1 period = 1 day | Industry Partner confirmation. The 20-day component leg and 23-day seat leg both sit inside the normal 20-45 day range for major ocean lanes |
| Delay penalties by segment | EV 0.5%, industrial 0.15%, grid 0.05% of price per day | Industry Partner guidance on a realistic range. The allocation flips on this, so it matters more than any other value |
| Contribution margins | EV 12%, industrial 14%, grid 10% | Anchor to disclosed gross margins from listed battery and component makers, or Industry Partner guidance. The allocation also flips on this |
| End-of-horizon lost share | Stated per segment | Industry Partner guidance on how much unserved demand is permanently lost rather than carried |
| Tier-1 ring-fenced volume | First 1,000 EV packs | Industry Partner view on which commitments are genuinely unbreakable, and at what volume |
| Qualified alternate supplier | Assumed available, 4-day lead | Industry Partner confirmation that a backup source may be assumed, and with what lead time. The source has one supplier and no alternative |
| Second-DC stock for repositioning | 120 packs, 2 days, $160 a pack | Industry Partner guidance |
| Tier-3 strategic weight | 0 by default | Industry Partner view on whether strategic value should carry weight, and how much |

Sensitivity results are reported in full in section 7 of `run_all.py` and on the
Sensitivity tab. The short version: what to do is robust across every tested
range; who to serve is not, and flips on margins, on the EV delay penalty and on
the strategic weight.

## One limitation to state plainly

The decision record is append-only and refuses updates and deletes at the
database level. On Streamlit Community Cloud the file itself is wiped when the
app sleeps or redeploys, so the trail is tamper-proof while it exists but not
durable. Download it after a session, or point `TWIN_DB` at persistent storage.
Only `auditlog.py` changes if this moves to PostgreSQL.
