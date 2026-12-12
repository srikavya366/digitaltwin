
# Two apps

`net_app.py` is the general one: upload a workbook describing ANY network -
any number of suppliers, materials, plants, warehouses, lanes and customers -
and it plans it. Nothing about the network is in the code.

    py -m streamlit run net_app.py

`app.py` is the ABC case specifically, with its own sliders and the alert
parser. Use it for the walkthrough of this project; use `net_app.py` when
handing the tool to someone else.

## Handing it over

Give them the folder and these three lines:

    py -m pip install -r requirements.txt
    py -m streamlit run net_app.py

Then: download the network template from the sidebar, replace the rows with
their own network, upload it. The template ships prefilled with the ABC case,
so uploading it unchanged must deliver 1,451 units - a check they can run
before trusting it with their own data.

The network workbook has ten sheets: Settings, Nodes, Materials, BOM, Lanes,
Production, Opening inventory, Scheduled receipts, Demand, Recovery options.
Bad references are caught on upload and reported in plain words, naming the
sheet and the value.

# ABC Components digital twin

Team 13 | IIM Udaipur GSCM 2026-27 | Industry partner: Infosys

Runs the full decision cycle: baseline, one disruption, six recovery options
compared on the same disrupted state, allocation against two naive rules,
low/base/high sensitivity, and an approval trail.

## The app

For the clickable version:

    py -m pip install -r requirements.txt
    py -m streamlit run app.py

Your browser opens on the twin. Pick a scenario in the left panel - or paste a
plain-text alert and let the agent turn it into one - and the plan re-solves as
you change anything. Approve or override on the last tab; both are written to
`approval_log.csv`.

Press Ctrl+C in the terminal to stop it.

## Running it from the command line

You need Python 3.9 or newer. Check with:

    python --version

If that fails, try `python3 --version`. If neither works, install Python from
python.org and tick "Add Python to PATH" during setup on Windows.

Then, from a terminal, in this folder:

    pip install pulp highspy openpyxl
    python run_all.py

On Mac or Linux use `pip3` and `python3` if the plain commands are missing.

It takes a few seconds, prints every finding, and writes
`ABC_digital_twin_results.xlsx` next to the code. No internet needed.

### If the solver complains

`highspy` supplies the solver. If `pip install highspy` fails on your machine,
the code falls back to CBC, which ships with PuLP 2.x:

    pip install "pulp<3"

The code runs on PuLP 2.x and 4.x; `lp.py` papers over the differences.

## The files

| File | What it does |
| --- | --- |
| `config.py` | Every number: source data, extension layer, recovery options. Change things here. |
| `engine.py` | The baseline simulator and the time-phased optimiser. |
| `scenarios.py` | Option comparison, naive-rule benchmarks, sensitivity. |
| `report.py` | Writes the results workbook. |
| `run_all.py` | Runs everything and prints the findings. Start here. |
| `lp.py` | PuLP 2.x / 4.x compatibility. Nothing to change. |
| `app.py` | The Streamlit app. Inputs, charts, approve and override. |
| `agent.py` | The agentic layer: alert intake, explanation, approval routing, summary drafting. It reads the engine's output and never computes a number. |

## Things worth trying

Open `config.py` and edit, then re-run `python run_all.py`:

- `BUILD_CAPACITY` 294 -> 600. Delivered volume does not move. Capacity never binds.
- `RECOVERY['air']['max_kits']` 600 -> 0. Watch the recommendation collapse.
- `RECOVERY['air']['lead_days']` 5 -> 15. The option now lands outside the horizon and stops being worth anything.
- `SEGMENTS['IND']['margin']` 0.14 -> 0.08. The allocation flips to the EV customer.
- `SEGMENTS['EV']['tier1_minimum']` 1000 -> 2500. The commitment can no longer be met and the model escalates instead of relaxing it.

To change the disruption, edit the call in `run_all.py`:

    dis = engine.apply_disruption(base, 'shipment_delay', from_day=66, to_day=72)

Other kinds: `capacity_cut(start, end, severity)` and
`material_shortage(day, component, severity)`.

## Validation

`run_all.py` step 1 checks the simulator against the published three-component
workbook. It must report 1,451 supplied, 1,552 never delivered, 2,499 short on
date and 11,487 backlog unit-days. If it does not, something has been changed
that should not have been.

## Data

Network structure, BOM, capacities, lead times, demand, opening stock and
in-flight flows come unchanged from Moetz, Quetschlich & Otto (2020),
Mendeley Data, CC BY 4.0, doi.org/10.17632/pr3sdy5vp3.1.

Every commercial figure is a labelled team assumption recorded in `config.py`
and on the Assumptions sheet of the results workbook. No Infosys or client
data is used.
