"""Synthesise a year of daily operating history for the ABC network.

Everything here is generated, never observed. It exists so the forecast layer
has something to learn from and so the daily loop has something to replay.
A fixed seed makes it reproducible: the same command gives the same year.

Each stream is written as the shape the real source system would hand over,
so swapping synthetic for live means changing the loader, not the model.
"""
import csv, os, random, math, datetime as dt

SEED = 20261214
START = dt.date(2025, 12, 15)
DAYS = 365
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'data')

CUSTOMERS = ['EV', 'IND', 'GRID']
COMPONENTS = ['C1', 'C2', 'C3']
BOM = {'C1': 10, 'C2': 6, 'C3': 4}
LANES = {'L_C1': ('SUP1', 'PLANT', 'C1', 20),
         'L_C2': ('SUP1', 'PLANT', 'C2', 20),
         'L_C3': ('SUP1', 'PLANT', 'C3', 20)}

EV_MEAN = 214.5          # matches the 3,003 over 14 days in the source horizon
IND_SHARE, GRID_SHARE = 0.20, 0.12
PLANT_CAPACITY = 294


# Named stress episodes. Deterministic, so they can be pointed at in a review
# and explained. The background noise above is random; these are the story.
EPISODES = [
    dict(name='Port congestion, east-west lane', kind='logistics',
         start=118, length=26, extra_lead=(8, 19),
         note='Berth backlog at the load port. Transit stretches, nothing is lost.'),
    dict(name='Tier-2 supplier fire', kind='supply',
         start=198, length=24, short=(0.45, 0.75),
         note='Cell-module sub-supplier offline. Orders confirmed, quantities cut.'),
    dict(name='Launch demand surge', kind='demand',
         start=268, length=21, uplift=(1.45, 1.8),
         note='Customer brings a model launch forward. Orders spike, dates hold.'),
    dict(name='Press line failure', kind='capacity',
         start=322, length=9, downtime=(9, 16),
         note='Unplanned mechanical failure, partial shifts only.'),
]


MODE = 'synthetic'
SOURCE_NOTE = 'Four invented episodes. Nothing here was observed.'


def _load_manifest():
    """If realhistory.py has written a manifest, generate THAT span instead.

    This keeps every process consistent. detect.py and daily.py read START,
    DAYS and EPISODES from this module, so overriding them here means they
    line up with whatever is actually in data/ without any of them knowing
    where it came from.
    """
    global START, DAYS, EPISODES, MODE, SOURCE_NOTE
    path = os.path.join(OUT, 'history_manifest.json')
    if not os.path.exists(path):
        return
    try:
        import json
        with open(path, encoding='utf-8') as f:
            m = json.load(f)
        START = dt.date.fromisoformat(m['start'])
        DAYS = int(m['days'])
        EPISODES = m['episodes']
        for e in EPISODES:                      # JSON has lists; the code wants tuples
            for k in ('extra_lead', 'short', 'uplift', 'downtime'):
                if k in e and isinstance(e[k], list):
                    e[k] = tuple(e[k])
        MODE = m.get('mode', 'real-event')
        SOURCE_NOTE = m.get('note', '')
    except Exception as exc:                    # a broken manifest must not hide itself
        print(f'history: ignoring data/history_manifest.json ({exc})')


_load_manifest()


def episode_on(i, kind):
    for e in EPISODES:
        if e['kind'] == kind and e['start'] <= i < e['start'] + e['length']:
            return e
    return None


def _days():
    return [START + dt.timedelta(days=i) for i in range(DAYS)]


def _write(name, rows, header):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


# ------------------------------------------------------------------ demand
def demand(rng):
    """Weekly rhythm, a mild annual trend, quarter-end pull-forward, noise.

    The EV customer orders to an assembly schedule, so weekdays dominate and
    weekends are near zero. Industrial is steadier. Grid storage is lumpy:
    project deliveries a few times a quarter.
    """
    rows, actuals = [], {}
    weekday_shape = [1.35, 1.05, 0.95, 1.20, 1.00, 0.30, 0.15]   # Mon..Sun
    for i, d in enumerate(_days()):
        trend = 1 + 0.08 * i / DAYS                       # 8% growth over the year
        season = 1 + 0.10 * math.sin(2 * math.pi * i / 365)
        qend = 1.25 if d.month in (3, 6, 9, 12) and d.day >= 25 else 1.0
        surge = episode_on(i, 'demand')
        qend *= rng.uniform(*surge['uplift']) if surge else 1.0
        ev = EV_MEAN * weekday_shape[d.weekday()] * trend * season * qend
        ev = max(0, round(rng.gauss(ev, ev * 0.18)))
        ind = max(0, round(rng.gauss(EV_MEAN * IND_SHARE * trend, EV_MEAN * 0.05)))
        grid = 0
        if d.day in (8, 22) and rng.random() < 0.75:
            grid = round(rng.uniform(120, 260))
        for cust, qty in (('EV', ev), ('IND', ind), ('GRID', grid)):
            if qty:
                rows.append([d.isoformat(), cust, 'PACK', qty,
                             (d + dt.timedelta(days=rng.choice([10, 12, 14, 14, 16]))).isoformat()])
                actuals[(d, cust)] = qty
    return rows, actuals


# ---------------------------------------------------------------- receipts
def receipts(rng):
    """Purchase orders placed, promised and actually arriving.

    Ocean transit is planned at 20 days. Reality is a long right tail, and
    congestion is autocorrelated: a bad week stays bad.
    """
    rows, lane_rows = [], []
    congestion = 0.0
    po = 1000
    for i, d in enumerate(_days()):
        congestion = max(0.0, min(1.0, congestion * 0.90 + rng.gauss(0, 0.11)))
        if rng.random() < 0.012:
            congestion = min(1.0, congestion + rng.uniform(0.35, 0.7))
        if d.weekday() not in (0, 3):      # orders placed Mondays and Thursdays
            continue
        packs = round(rng.gauss(EV_MEAN * 3.5, EV_MEAN * 0.5))
        po += 1
        for lane, (frm, to, mat, planned) in LANES.items():
            base = rng.choice([0, 0, 0, 1, 1, 2])
            tail = 0
            if rng.random() < 0.10 + 0.25 * congestion:
                tail = round(rng.triangular(3, 20, 6))
            port = episode_on(i, 'logistics')
            if port:
                tail += round(rng.uniform(*port['extra_lead']))
            delay = base + tail + round(6 * congestion)
            actual = planned + delay
            qty = max(0, packs) * BOM[mat]
            short = 0
            if rng.random() < 0.05:
                short = round(qty * rng.uniform(0.05, 0.40))
            outage = episode_on(i, 'supply')
            if outage:
                short = max(short, round(qty * rng.uniform(*outage['short'])))
            rows.append([d.isoformat(), f'PO{po}', 'SUP1', to, mat, qty - short,
                         (d + dt.timedelta(days=planned)).isoformat(),
                         (d + dt.timedelta(days=actual)).isoformat(),
                         short, lane])
            lane_rows.append([d.isoformat(), lane, frm, to, mat, planned, actual,
                              delay, round(congestion, 3),
                              'held' if tail >= 8 else ('late' if delay > 2 else 'on time')])
    return rows, lane_rows


# -------------------------------------------------------------- production
def production(rng):
    """Planned versus actual build, with downtime and its stated reason."""
    rows = []
    reasons = ['planned maintenance', 'tooling changeover', 'line fault',
               'labour shortage', 'power interruption', 'material starvation']
    for i, d in enumerate(_days()):
        if d.weekday() == 6:
            rows.append([d.isoformat(), 'PLANT', 'PACK', 0, 0, 24.0, 'weekly shutdown'])
            continue
        planned = PLANT_CAPACITY
        down, reason = 0.0, ''
        fail = episode_on(i, 'capacity')
        if fail:
            down, reason = round(rng.uniform(*fail['downtime']), 1), 'press line failure'
        r = rng.random() if not fail else 1.0
        if r < 0.05:
            down, reason = round(rng.uniform(2, 10), 1), rng.choice(reasons)
        elif r < 0.09:
            down, reason = round(rng.uniform(0.5, 2), 1), 'minor stoppage'
        actual = max(0, round(planned * (1 - down / 24)))
        rows.append([d.isoformat(), 'PLANT', 'PACK', planned, actual, down, reason])
    return rows


# ----------------------------------------------------------------- quality
def quality(rng):
    rows = []
    for d in _days():
        for mat in COMPONENTS:
            if rng.random() < 0.30:
                continue
            inspected = round(rng.uniform(400, 3000))
            rate = rng.uniform(0.001, 0.012)
            if rng.random() < 0.02:
                rate = rng.uniform(0.05, 0.30)       # a bad batch
            rejected = round(inspected * rate)
            hold = 0
            if rejected and rate > 0.04:
                hold = rng.choice([1, 2, 3, 5])
            rows.append([d.isoformat(), 'PLANT', mat, inspected, rejected,
                         round(rate, 4), hold])
    return rows


# -------------------------------------------------------------- inventory
def inventory(rng, receipt_rows, production_rows):
    """End-of-day stock, derived from arrivals and consumption so it ties out."""
    arrive = {}
    for r in receipt_rows:
        key = (dt.date.fromisoformat(r[7]), r[4])
        arrive[key] = arrive.get(key, 0) + int(r[5])
    built = {dt.date.fromisoformat(r[0]): int(r[4]) for r in production_rows}
    stock = {m: 3000 for m in COMPONENTS}
    rows = []
    for d in _days():
        made = built.get(d, 0)
        feasible = min(stock[m] // BOM[m] for m in COMPONENTS)
        made = min(made, feasible)
        for m in COMPONENTS:
            stock[m] += arrive.get((d, m), 0)
            stock[m] -= made * BOM[m]
            rows.append([d.isoformat(), 'PLANT', m, stock[m]])
        rows.append([d.isoformat(), 'PLANT', 'PACK', made])
    return rows


# ------------------------------------------------------------- disruptions
def disruptions(rng, lane_rows, production_rows, quality_rows):
    """The event log a control tower would raise, derived from the streams above."""
    rows = []
    for r in lane_rows:
        if r[9] == 'held':
            rows.append([r[0], 'logistics', f'lane {r[1]}', r[7], r[7],
                         'carrier milestone feed',
                         f'{r[1]} running {r[7]} days beyond the planned {r[5]}'])
    for r in production_rows:
        if r[5] >= 4:
            rows.append([r[0], 'capacity', 'PLANT', round(r[5] / 24, 2), 1,
                         'MES downtime record', f'{r[6]}, {r[5]} hours lost'])
    for r in quality_rows:
        if r[6]:
            rows.append([r[0], 'quality', f'PLANT {r[2]}', r[5], r[6],
                         'QMS hold notice',
                         f'reject rate {r[5]:.1%} on {r[3]} units, {r[6]}-day hold'])
    days = _days()
    for e in EPISODES:
        rows.append([days[e['start']].isoformat(), e['kind'], e['name'], 1.0,
                     e['length'], 'risk monitoring feed', e['note']])
    rows.sort(key=lambda x: x[0])
    return rows


# -------------------------------------------------------------- eta updates
def eta_updates(rng, receipt_rows):
    """What a visibility platform would have reported while the ship was at sea.

    A tracker does not hand you an arrival date. It hands you an ETA, revised
    every few days as the voyage progresses. That revision trail is the part
    with real value: a worsening ETA is visible while the vessel is still
    mid-ocean, days or weeks before any shipment is actually late.

    Delay is revealed progressively, not all at once. The exponent below makes
    roughly half of an eventual delay visible by a third of the way through,
    which is how congestion behaves: a ship sitting at anchor is observable
    long before it misses its berth.
    """
    rows = []
    for r in receipt_rows:
        ordered = dt.date.fromisoformat(r[0])
        po, lane, mat = r[1], r[9], r[4]
        promised = dt.date.fromisoformat(r[6])
        actual = dt.date.fromisoformat(r[7])
        planned_days = (promised - ordered).days
        actual_days = (actual - ordered).days
        delay = actual_days - planned_days
        step = 4
        for t in range(step, actual_days + 1, step):
            revealed = min(1.0, (t / max(1, actual_days)) ** 0.6)
            noise = rng.gauss(0, 0.8) if delay else rng.gauss(0, 0.4)
            eta_days = planned_days + delay * revealed + noise
            eta = ordered + dt.timedelta(days=int(round(eta_days)))
            rows.append([
                po, lane, mat, r[0],
                (ordered + dt.timedelta(days=t)).isoformat(),
                eta.isoformat(), promised.isoformat(),
                round(eta_days - planned_days, 1),
                max(0, actual_days - t),
            ])
    return rows


def build(seed=SEED):
    rng = random.Random(seed)
    dem, _ = demand(rng)
    rec, lanes = receipts(rng)
    prod = production(rng)
    qual = quality(rng)
    inv = inventory(rng, rec, prod)
    dis = disruptions(rng, lanes, prod, qual)
    etas = eta_updates(rng, rec)

    written = [
        _write('demand_history.csv', dem,
               ['order_date', 'customer', 'material', 'quantity', 'requested_delivery_date']),
        _write('receipts_history.csv', rec,
               ['order_date', 'po_id', 'supplier', 'destination', 'material',
                'quantity', 'promised_arrival', 'actual_arrival', 'short_shipped', 'lane']),
        _write('lane_events.csv', lanes,
               ['order_date', 'lane', 'from_node', 'to_node', 'material',
                'planned_lead_days', 'actual_lead_days', 'delay_days',
                'congestion_index', 'status']),
        _write('production_history.csv', prod,
               ['date', 'node', 'material', 'planned_units', 'actual_units',
                'downtime_hours', 'reason']),
        _write('quality_events.csv', qual,
               ['date', 'node', 'material', 'inspected', 'rejected',
                'reject_rate', 'hold_days']),
        _write('inventory_snapshots.csv', inv, ['date', 'node', 'material', 'on_hand']),
        _write('disruption_log.csv', dis,
               ['date', 'type', 'scope', 'severity', 'duration_days',
                'source_system', 'description']),
        _write('eta_updates.csv', etas,
               ['po_id', 'lane', 'material', 'order_date', 'observed_on',
                'eta_date', 'promised_arrival', 'drift_days', 'days_to_arrival']),
    ]
    return written


if __name__ == '__main__':
    for p in build():
        n = sum(1 for _ in open(p)) - 1
        print(f'{os.path.basename(p):26s} {n:6,} rows')
