# Changes, 13 December 2026

This branch applies the review of the prototype against the 14 November action plan and the Industry Partner's 13 November asks. Every change was re-run and checked: `py run_all.py` passes all validation, and both apps were tested headless with no errors.

## Figures that changed: update the guide, deck and report

| Figure | Before | Now | Why |
|---|---|---|---|
| Delivered with full recovery | 1,884 | **2,004** | New lever: 120 packs repositioned from a second DC |
| Recovery cost | $358,320 | **$377,520** | Includes repositioning (120 × $160) |
| Net value of the recommended plan | $800,128 | **$286,783** | Now subtracts the end-of-horizon cost ($625,185) of packs still owed on day 74. Before, those were free |
| Beats the best simple rule by | $107,589 (15.5%) vs "first come, first served" | **$134,055** vs genuine first come, first served | The old "first come" rule served the largest backlog, not the oldest order, and gave the same result as the priority rule. On the old settings, a genuine first come, first served would have cut the margin to $81,923 |
| Shadow price, packs at customer | $1,092 | **$1,466** | End-of-horizon valuation: a missing pack now costs more than its in-horizon penalty |
| Recovery cost in the network app | 706,320 | **377,520** (matches `app.py`) | Template bug: air and alternate costs were per component, so a 20-component kit cost double |

Unchanged: 1,451 baseline, 798 after the day-66 hold, the 202-pack tier-1 breach, and every source reconciliation figure.

## New: what the 14 November plan asked for and was missing

- **Revenue at risk kept apart from confirmed loss** (`kpis.py`, Money at risk tab and sheet). Packs at risk are those not delivered on their due date, counted once. They split into recovered late + carried over + lost, and the split is checked to add up.
- **Inventory repositioning** as a recovery lever: 120 packs from a second regional DC, 2 days, $160 a pack. Sales joins the approval route, because the stock was another region's buffer.
- **Hand-worked example** (`WORKED_EXAMPLE.md`) plus **conservation checks** on every plan (`validate.py`). Nothing created, nothing double counted, and the engine must match the hand calculation exactly.
- **Tier 3, strategic priority**, as a governance weight. Default 0; at $500 a pack it flips the allocation to EV. It is excluded from all money figures.
- **End-of-horizon valuation**: lost share × contribution, plus 8 carry-over days of penalty for the rest.
- **The structural shortfall shown separately**: "37% covered before anything goes wrong", and "the disruption still costs $736,960 after recovery" against the best undisrupted plan.

## Bugs fixed

1. The alert parser read "quality hold … 40% rejected" as a shipping delay. It now checks quality and shortage words first, reads "six days" in words, and reads day ranges such as "days 66 to 68".
2. The agent always said "capacity is not binding". It now reads the capacity shadow prices. Capacity does bind on timing: days 66–68 in the baseline, and 65–67 and 72 after recovery.
3. The app's sliders and uploads wrote into the shared `config.py`, so two people using the app at once changed each other's numbers. Commercial settings now travel inside each session's inputs, and a test confirms that one session's slider leaves the config and a second session untouched.
4. In the network template, recovery costs were per component, not per kit (see the table above). Fixed: $14 and $22.50 a component, which is $280 and $450 a kit.
5. The network app's Options tab tested each component alone, so every row showed zero value. Options now have a **Group** column, and a kit is toggled and compared as one.
6. The network app said "No disruption applied" while a disruption was active. It now explains a disruption that only shifts timing.
7. The network template had no tier-1 rows, so the network app never escalated. The first 1,000 EV packs are now tier 1, matching `app.py`.
8. The approval log was a CSV with no protection. It is now SQLite with triggers that refuse UPDATE and DELETE. Each row stores a copy of its inputs and a fingerprint of them, and there is a download button.

## Also

- Air freight of cell modules is labelled DG Class 9 (cargo aircraft only, at most 30% state of charge, IATA PI 965), with a matching row in the assumptions register.
- Currency is shown on every money figure.
- New sensitivity rows: repositioning cost, EV lost share, EV strategic weight.
- `__pycache__` is removed from the repository and a `.gitignore` is added.

## Still open, for the team

- **Values the Industry Partner must confirm:** lost shares, the strategic weight, the second-DC stock, and the penalties. All are labelled illustrative.
- **The decision record on Community Cloud:** it is wiped when the app sleeps. Download it after each session, or move to PostgreSQL (only `auditlog.py` changes).
- **Deployment:** set the main file to `app.py` and make the app public (README → Deploying).
