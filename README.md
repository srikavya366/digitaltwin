# One app, two pages

`app.py` and `net_app.py` are now identical thin entry points. Whichever one
Streamlit runs, you get the same app with a page switcher at the top of the
sidebar:

* **ABC case** - the project's story: allocation against naive rules, money at
  risk, sensitivity. Seven tabs.
* **Any network** - upload a workbook describing any network and plan it.

So a single deployed app carries everything; there is no need for two.

    py -m streamlit run app.py

The pages themselves are `page_abc.py` and `page_network.py`. Only the entry
file may call `st.set_page_config`, which is why the page files no longer do.
`ui.py` holds the shared number and table formatting.

# ABC Components digital twin

Team 13 | IIM Udaipur GSCM 2026-27 | Industry partner: Infosys

Runs the full decision cycle: a reconciled baseline, one disruption, recovery options compared on the same disrupted state, allocation against three simple rules, revenue at risk kept apart from confirmed loss, low/base/high sensitivity, and an append-only approval trail.

## Two apps

`app.py` is the ABC case: alert parser, commercial sliders, Allocation, Money at risk and Sensitivity tabs. **Use it for the walkthrough and the Industry Partner review.**

    py -m pip install -r requirements.txt
    py -m streamlit run app.py

`net_app.py` is the general one: upload a workbook describing any network and it plans it. Nothing about the network is in the code. Use it when handing the tool to someone else.

    py -m streamlit run net_app.py

The network template ships prefilled with the ABC case, so uploading it unchanged must give the same answers as `app.py`: 1,451 packs in the baseline, 798 after the day-66 hold, and 2,004 with all four recovery options.

## Deploying on Streamlit Community Cloud

One repository can serve both apps as two deployments:

1. On share.streamlit.io open the existing app, then **Settings → General → Main file path**, and set it to `app.py`. This is the one to show.
2. Optionally create a second app from the same repository with main file `net_app.py`.
3. Under **Settings → Sharing**, make the app public, or invite the reviewers' emails. Check the link in a private browser window.

The decision record lives in `decisions.db`, which Community Cloud wipes when the app sleeps. Use **Download the decision record** at the end of a session.

## Running it from the command line

    py -m pip install pulp highspy openpyxl pandas
    py run_all.py

It prints every finding, runs every check, and writes `ABC_digital_twin_results.xlsx`. If `highspy` will not install, the code falls back to the CBC solver that ships with PuLP.

## The files

| File | What it does |
| --- | --- |
| `config.py` | Every number: source data, extension layer, recovery options, tiers, end-of-horizon rule. |
| `engine.py` | The baseline simulator and the time-phased optimiser. |
| `scenarios.py` | Option comparison, the three simple-rule benchmarks, sensitivity. |
| `kpis.py` | Revenue at risk, recovered late, carried over and confirmed loss, with nothing counted twice. |
| `validate.py` | Conservation checks on every plan, plus the hand-worked example. |
| `WORKED_EXAMPLE.md` | A four-day example to check with a calculator; the engine must match it. |
| `agent.py` | Alert intake, explanation, approval routing, summary drafting. It reads the engine's output and never computes a number. |
| `auditlog.py` | Append-only SQLite decision record. The database refuses edits and deletes. |
| `report.py` | Writes the results workbook. |
| `run_all.py` | Runs everything and prints the findings. Start here. |
| `app.py`, `net_app.py` | The two Streamlit apps. |
| `netmodel.py`, `net_template.py` | The generic network engine and its prefilled template. |
| `inputs_io.py` | Reads and writes the ABC inputs workbook. |
| `lp.py` | PuLP 2.x / 4.x compatibility. Nothing to change. |
| `CHANGES.md` | What changed on 13 December and why, with old and new figures. |

## How the model treats contracts (Industry Partner, 13 Nov)

| Tier | In the model |
| --- | --- |
| 1 Hard | `tier1_minimum`: never relaxed. A shortfall is escalated and reported. |
| 2 Soft contractual | The daily delay penalty. |
| 3 Strategic | `strategic_weight`: a per-pack priority set by Supply Planning with Sales. It steers the plan but is not money, so it is excluded from every reported figure. Default 0. |
| 4 Commercial | Contribution, penalties and recovery cost in the objective. |

Packs still owed on day 74 are not free. Each segment loses `lost_share` of them outright. The rest wait `CARRY_DAYS` (8) more days, until the day-80 shipment is built and delivered, and pay the daily penalty for those days.

## Things worth trying

Edit `config.py`, then re-run `py run_all.py`:

- `BUILD_CAPACITY` 294 -> 600. Delivered volume does not move; net value improves slightly, because capacity binds on timing only.
- `RECOVERY['air']['max_kits']` 600 -> 0. Watch the recommendation shift to the other levers.
- `SEGMENTS['EV']['strategic_weight']` 0 -> 500. The allocation flips to the EV customer.
- `SEGMENTS['EV']['tier1_minimum']` 1000 -> 2500. The commitment can no longer be met, and the model escalates instead of relaxing it.

## Validation

`run_all.py` section 1 checks three things:

1. The simulator reproduces the published workbook: 1,451 supplied, 1,552 never delivered, 2,499 short on date, 11,487 backlog unit-days.
2. Every plan passes the conservation checks: nothing is created and nothing is counted twice.
3. The engine matches the hand calculation in `WORKED_EXAMPLE.md` exactly.

## Data

Network structure, BOM, capacities, lead times, demand, opening stock and in-flight flows come unchanged from Moetz, Quetschlich & Otto (2020), Mendeley Data, CC BY 4.0, doi.org/10.17632/pr3sdy5vp3.1.

Every commercial figure is a labelled team assumption, recorded in `config.py` and on the Assumptions sheet of the results workbook. No Infosys or client data is used.

The baseline is short by design of the source data: 1,451 packs can reach customers against 3,964 demanded. The added industrial and grid segments (20% and 12% of EV volume) are not given extra supply. This is the fallback the 14 November action plan allowed: kits are interchangeable, so matching supply would be diverted to EV and the allocation test would disappear. The app therefore reports this structural shortfall separately from the cost of any disruption.
