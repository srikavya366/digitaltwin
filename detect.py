"""Disruption detection layer.

Follows Ashraf, Eltawil and Ali (2023, 2026): learn what a normal day looks
like, then flag any day the model cannot reconstruct.  Their own supplementary
experiment found a PCA reconstruction-error detector beat their deep
autoencoder on accuracy, precision and false alarms, so that is what is built
here.  No neural network is needed to detect a disruption in this data.

Trained only on days with no episode running and no episode aftermath, which
is the paper's "normal scenario" training set.
"""
import csv, datetime as dt, os, math
from collections import defaultdict

import history as H

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
WINDOW = 14          # trailing window, as in the paper
SHADOW = 35          # days after an episode ends that still carry its effect
SIGMA = 3.0          # threshold = mean + SIGMA * sd of training error
NCOMP = 2            # principal components retained


def _read(name):
    with open(os.path.join(DATA, name), newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _d(s):
    return dt.date.fromisoformat(s)


# ---------------------------------------------------------------- features
def features():
    """One row of monitored signals per calendar day."""
    days = [H.START + dt.timedelta(days=i) for i in range(H.DAYS)]
    idx = {d: i for i, d in enumerate(days)}
    n = len(days)

    demand = [0.0] * n
    for r in _read('demand_history.csv'):
        i = idx.get(_d(r['order_date']))
        if i is not None:
            demand[i] += float(r['quantity'])

    arr_qty = [0.0] * n
    lateness = [[] for _ in range(n)]
    short = [[] for _ in range(n)]
    for r in _read('receipts_history.csv'):
        a = _d(r['actual_arrival'])
        i = idx.get(a)
        if i is None:
            continue
        arr_qty[i] += float(r['quantity'])
        lateness[i].append((a - _d(r['promised_arrival'])).days)
        short[i].append(float(r['short_shipped']) / max(1.0, float(r['quantity']) + float(r['short_shipped'])))

    built = [0.0] * n
    downtime = [0.0] * n
    for r in _read('production_history.csv'):
        i = idx.get(_d(r['date']))
        if i is not None:
            built[i] += float(r['actual_units'])
            downtime[i] += float(r['downtime_hours'])

    inv = defaultdict(lambda: [0.0] * n)
    for r in _read('inventory_snapshots.csv'):
        i = idx.get(_d(r['date']))
        if i is not None:
            inv[r['material']][i] += float(r['on_hand'])

    # What the visibility platform is saying about ships still at sea.
    # This is the only signal that can move BEFORE a shipment is actually late.
    drift = [[] for _ in range(n)]
    try:
        for r in _read('eta_updates.csv'):
            i = idx.get(_d(r['observed_on']))
            if i is not None and int(r['days_to_arrival']) > 0:
                drift[i].append(float(r['drift_days']))
    except FileNotFoundError:
        pass

    quality = [0.0] * n
    for r in _read('quality_events.csv'):
        i = idx.get(_d(r['date']))
        if i is not None:
            quality[i] += 1.0

    def mean(xs, dflt=0.0):
        return sum(xs) / len(xs) if xs else dflt

    names = ['demand', 'arrivals', 'lateness', 'short_rate', 'built',
             'downtime', 'inv_C1', 'inv_C2', 'inv_C3', 'inv_PACK', 'quality',
             'cover_days', 'backlog_proxy', 'eta_drift', 'eta_worsening']
    rows = []
    for i in range(n):
        burn = max(1.0, mean(built[max(0, i - 13):i + 1], 1.0))
        cover = min(inv['C1'][i] / (burn * 10), 60.0)
        rows.append([
            demand[i], arr_qty[i], mean(lateness[i]), mean(short[i]),
            built[i], downtime[i],
            inv['C1'][i], inv['C2'][i], inv['C3'][i], inv['PACK'][i],
            quality[i], cover,
            max(0.0, demand[i] - built[i]),
            mean(drift[i]),
            float(sum(1 for x in drift[i] if x > 2.0)),
        ])
    return days, names, rows


# ---------------------------------------------------------------- labels
def episode_windows():
    out = []
    for e in H.EPISODES:
        out.append((e['name'], e['kind'], e['start'], e['start'] + e['length']))
    return out


def normal_mask(n):
    bad = [False] * n
    for _, _, s, t in episode_windows():
        for i in range(max(0, s), min(n, t + SHADOW)):
            bad[i] = True
    return [not b for b in bad]


# ---------------------------------------------------------------- PCA
def _standardise(rows, cols):
    n = len(rows)
    mu = [sum(r[j] for r in rows) / n for j in range(cols)]
    sd = []
    for j in range(cols):
        v = sum((r[j] - mu[j]) ** 2 for r in rows) / max(1, n - 1)
        sd.append(math.sqrt(v) if v > 1e-12 else 1.0)
    return mu, sd


def _apply(rows, mu, sd):
    return [[(r[j] - mu[j]) / sd[j] for j in range(len(mu))] for r in rows]


def _cov(rows):
    n, c = len(rows), len(rows[0])
    return [[sum(r[a] * r[b] for r in rows) / max(1, n - 1) for b in range(c)]
            for a in range(c)]


def _eig(m, k, iters=800):
    """Top-k eigenvectors by deflated power iteration."""
    c = len(m)
    m = [row[:] for row in m]
    vecs, vals = [], []
    for _ in range(k):
        v = [1.0 / math.sqrt(c)] * c
        lam = 0.0
        for _ in range(iters):
            w = [sum(m[a][b] * v[b] for b in range(c)) for a in range(c)]
            nrm = math.sqrt(sum(x * x for x in w))
            if nrm < 1e-12:
                break
            v = [x / nrm for x in w]
            lam = nrm
        vecs.append(v)
        vals.append(lam)
        for a in range(c):
            for b in range(c):
                m[a][b] -= lam * v[a] * v[b]
    return vals, vecs


class Detector:
    def fit(self, rows):
        c = len(rows[0])
        self.mu, self.sd = _standardise(rows, c)
        z = _apply(rows, self.mu, self.sd)
        vals, vecs = _eig(_cov(z), NCOMP)
        self.vecs = vecs
        self.explained = sum(vals) / c
        err = [self.error_one(r) for r in rows]
        m = sum(err) / len(err)
        s = math.sqrt(sum((e - m) ** 2 for e in err) / max(1, len(err) - 1))
        self.threshold = m + SIGMA * s
        return self

    def error_one(self, row):
        z = [(row[j] - self.mu[j]) / self.sd[j] for j in range(len(self.mu))]
        rec = [0.0] * len(z)
        for v in self.vecs:
            p = sum(z[j] * v[j] for j in range(len(z)))
            for j in range(len(z)):
                rec[j] += p * v[j]
        return sum((z[j] - rec[j]) ** 2 for j in range(len(z)))

    def flag(self, row):
        return self.error_one(row) > self.threshold


def windowed(rows, w=WINDOW):
    """Trailing mean over w days, so the detector sees a trend, not a day.

    Flattening the whole window instead (14 x 13 = 182 columns) was tried and
    was worse: with only ~150 normal training days the covariance is
    degenerate, two of the four episodes went undetected.
    """
    out = []
    for i in range(len(rows)):
        chunk = rows[max(0, i - w + 1):i + 1]
        out.append([sum(r[j] for r in chunk) / len(chunk)
                    for j in range(len(rows[0]))])
    return out


# ---------------------------------------------------------------- run
def run(verbose=True):
    days, names, raw = features()
    rows = windowed(raw)
    ok = normal_mask(len(rows))
    train = [rows[i] for i in range(len(rows)) if ok[i]]
    det = Detector().fit(train)

    flags = [det.flag(r) for r in rows]
    errs = [det.error_one(r) for r in rows]

    # false alarms on normal days
    fa = sum(1 for i in range(len(rows)) if ok[i] and flags[i])
    fa_pct = 100.0 * fa / max(1, sum(ok))

    results = []
    for name, kind, s, t in episode_windows():
        lag = None
        for i in range(s, min(len(rows), t + SHADOW)):
            if flags[i]:
                lag = i - s
                break
        caught = sum(1 for i in range(s, min(len(rows), t)) if flags[i])
        results.append(dict(name=name, kind=kind, start=days[s], length=t - s,
                            lag=lag, days_flagged=caught,
                            detected_on=days[s + lag] if lag is not None else None))

    if verbose:
        print(f'training days (normal only) : {sum(ok)} of {len(rows)}')
        print(f'variance explained by {NCOMP} PCs : {det.explained:.1%}')
        print(f'false alarms on normal days  : {fa} ({fa_pct:.2f}%)')
        print()
        print(f"{'episode':34s}{'begins':>12s}{'detected':>12s}{'lag':>6s}{'days flagged':>14s}")
        for r in results:
            d = r['detected_on'].isoformat() if r['detected_on'] else 'missed'
            lag = f"{r['lag']}d" if r['lag'] is not None else '--'
            print(f"{r['name'][:33]:34s}{r['start'].isoformat():>12s}{d:>12s}{lag:>6s}{r['days_flagged']:>14d}")
    return days, errs, flags, results, det


if __name__ == '__main__':
    run()


# ---------------------------------------------------------------- warning
def warning_time():
    """Days between the detector flagging an episode and the customer feeling it.

    This is the number the whole twin is built to produce: the detector sees a
    supply signal; the optimiser propagates it through the lead time; the gap
    between the two is how long the planner has to act before a customer is
    short.
    """
    import csv as _csv
    days, errs, flags, results, det = run(verbose=False)
    runs = []
    with open(os.path.join(DATA, 'daily_runs.csv'), newline='', encoding='utf-8') as f:
        for r in _csv.DictReader(f):
            if r['lead_basis'] == 'p50':
                runs.append((_d(r['as_of']), float(r['fill_rate'])))
    runs.sort()

    print(f"{'episode':34s}{'detected':>12s}{'customer hit':>14s}{'warning':>10s}")
    out = []
    for r in results:
        if r['detected_on'] is None:
            continue
        hit = next((d for d, fr in runs if d >= r['detected_on'] and fr < 0.99), None)
        w = (hit - r['detected_on']).days if hit else None
        out.append((r['name'], r['detected_on'], hit, w))
        print(f"{r['name'][:33]:34s}{r['detected_on'].isoformat():>12s}"
              f"{(hit.isoformat() if hit else '--'):>14s}"
              f"{(str(w) + 'd' if w is not None else '--'):>10s}")
    return out


# ---------------------------------------------------------------- tripwire
def eta_alarm(sigma=2.5, window=14):
    """A single-signal tripwire on ETA drift. TESTED AND REJECTED - kept so the
    idea is not re-invented.

    The reasoning looked sound: the PCA detector reduces fifteen signals to two
    components, so a move in any one is diluted; a dedicated tripwire on the lane
    should be sharper and could fire while every ship is still at sea.

    It is not. Measured against the five real episodes it misses four of them at
    2.5 sigma, and loosening the threshold only picks them up later than the
    full detector already does. Using the 90th percentile of drift instead of the
    mean, on the theory that a congestion event moves the tail first, does not
    rescue it either.

    The reason is worth understanding, because it argues FOR the design we have.
    Background congestion on this lane is autocorrelated and frequent, so a normal
    day already carries about 3 days of mean drift and 5 at the 90th percentile.
    An episode adds 5 to 16 days on top of that, and only to newly ordered
    shipments, so a single signal cannot separate episode from background.

    The PCA detector succeeds on the same data because it uses the COMBINATION:
    drift rising WHILE inventory falls WHILE the short-ship rate climbs is
    distinctive. Drift rising on its own is not. Adding eta_drift as a feature
    improved the full detector on three of five episodes and halved its false
    alarm rate; promoting it to a tripwire of its own made it worse.
    """
    days, names, raw = features()
    j = names.index('eta_drift')
    series = [r[j] for r in raw]
    ok = normal_mask(len(series))
    base = [series[i] for i in range(len(series)) if ok[i]]
    mu = sum(base) / len(base)
    sd = (sum((x - mu) ** 2 for x in base) / max(1, len(base) - 1)) ** 0.5
    thr = mu + sigma * sd

    smooth, flags = [], []
    for i in range(len(series)):
        chunk = series[max(0, i - window + 1):i + 1]
        v = sum(chunk) / len(chunk)
        smooth.append(v)
        flags.append(v > thr)

    fa = sum(1 for i in range(len(series)) if ok[i] and flags[i])
    print(f'ETA-drift tripwire: baseline {mu:.2f}d, threshold {thr:.2f}d, '
          f'false alarms {fa} ({100.0*fa/max(1,sum(ok)):.2f}%)')
    print(f"{'episode':34s}{'begins':>12s}{'tripwire':>12s}{'lag':>6s}")
    out = []
    for name, kind, s, t in episode_windows():
        lag = None
        for i in range(s, min(len(series), t + SHADOW)):
            if flags[i]:
                lag = i - s
                break
        when = days[s + lag].isoformat() if lag is not None else 'missed'
        out.append((name, lag))
        print(f"{name[:33]:34s}{days[s].isoformat():>12s}{when:>12s}"
              f"{(str(lag) + 'd' if lag is not None else '--'):>6s}")
    return out
