"""The forecast layer.

Three things the twin needs that nobody can observe directly:

  demand        what each customer will order, by day
  lead time     how long a lane will actually take, not what it promises
  disruption    how often each kind of event happens, and how bad

All three are learned from the history files and all three are reported with
an interval, not a point. A plan built on a P50 lead time is a plan that is
late half the time, which is the single most common way these models mislead.

Pure Python on purpose: no statsmodels, no scikit-learn. Everything here can
be read and checked by hand, which matters more than the last point of
accuracy for a model somebody has to defend.
"""
import csv, os, math, datetime as dt
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
PERIOD = 7                      # weekly rhythm


def _read(name):
    with open(os.path.join(DATA, name), encoding='utf-8') as f:
        return list(csv.DictReader(f))


# --------------------------------------------------------- Holt-Winters
def holt_winters(series, period=PERIOD, alpha=0.3, beta=0.05, gamma=0.3, ahead=14):
    """Additive level, trend and seasonality. Returns (fitted, forecast)."""
    n = len(series)
    if n < 2 * period:
        last = series[-1] if series else 0.0
        return list(series), [last] * ahead

    seasons = n // period
    season_means = [sum(series[i*period:(i+1)*period]) / period for i in range(seasons)]
    overall = sum(season_means) / seasons
    seasonal = []
    for i in range(period):
        vals = [series[j*period + i] - season_means[j] for j in range(seasons)]
        seasonal.append(sum(vals) / len(vals))
    level = overall
    trend = (season_means[-1] - season_means[0]) / max(1, (seasons - 1) * period)

    fitted = []
    for t, y in enumerate(series):
        s = seasonal[t % period]
        fitted.append(level + trend + s)
        prev_level = level
        level = alpha * (y - s) + (1 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
        seasonal[t % period] = gamma * (y - level) + (1 - gamma) * s

    out = []
    for h in range(1, ahead + 1):
        out.append(max(0.0, level + h * trend + seasonal[(n + h - 1) % period]))
    return fitted, out


def _fit_params(series, ahead=14):
    """Small grid search on a held-out tail. Cheap and good enough."""
    if len(series) < 4 * PERIOD:
        return 0.3, 0.05, 0.3
    cut = len(series) - 4 * PERIOD
    train, test = series[:cut], series[cut:cut + ahead]
    best, best_err = (0.3, 0.05, 0.3), float('inf')
    for a in (0.1, 0.2, 0.3, 0.5):
        for b in (0.0, 0.05, 0.15):
            for g in (0.1, 0.3, 0.5):
                _, fc = holt_winters(train, ahead=len(test), alpha=a, beta=b, gamma=g)
                err = sum(abs(f - y) for f, y in zip(fc, test)) / max(1, len(test))
                if err < best_err:
                    best, best_err = (a, b, g), err
    return best



# ------------------------------------------------------------- Croston
def croston(series, alpha=0.1, ahead=14):
    """For intermittent demand: smooth the sizes and the gaps separately.

    Holt-Winters assumes something arrives most periods. Grid-storage orders
    arrive twice a month, so a seasonal model fits noise. Croston (1972) is
    the standard answer and gives a rate per period instead.
    """
    nz = [(i, v) for i, v in enumerate(series) if v > 0]
    if len(nz) < 2:
        return [0.0] * ahead
    size = nz[0][1]
    gap = max(1.0, nz[1][0] - nz[0][0])
    last = nz[0][0]
    for i, v in nz[1:]:
        size = alpha * v + (1 - alpha) * size
        gap = alpha * max(1, i - last) + (1 - alpha) * gap
        last = i
    return [max(0.0, size / max(gap, 1e-9))] * ahead


def seasonal_naive(series, ahead=14, period=PERIOD):
    return [series[-period + (i % period)] for i in range(ahead)]


METHODS = {
    'holt_winters': lambda s, ahead: holt_winters(
        s, ahead=ahead, **dict(zip(('alpha', 'beta', 'gamma'), _fit_params(s, ahead))))[1],
    'croston': lambda s, ahead: croston(s, ahead=ahead),
    'seasonal_naive': lambda s, ahead: seasonal_naive(s, ahead=ahead),
}


def select_method(series, ahead=14, folds=6):
    """Pick the method by rolling-origin backtest, not by preference.

    Returns (name, mae_by_method). An intermittent series will choose Croston
    on its own; a weekly-rhythm series will choose Holt-Winters.
    """
    err = {k: 0.0 for k in METHODS}
    n = 0
    step = max(ahead, (len(series) - 4 * PERIOD) // max(folds, 1))
    for f in range(folds):
        cut = len(series) - (folds - f) * step
        if cut < 4 * PERIOD:
            continue
        train, test = series[:cut], series[cut:cut + ahead]
        if len(test) < ahead:
            continue
        for name, fn in METHODS.items():
            fc = fn(train, ahead)
            err[name] += sum(abs(fc[i] - test[i]) for i in range(ahead))
        n += ahead
    if not n:
        return 'holt_winters', {}
    mae = {k: round(v / n, 1) for k, v in err.items()}
    return min(mae, key=mae.get), mae


# ------------------------------------------------------------- demand
def demand_series(as_of=None):
    """Daily ordered quantity per customer, zero-filled, up to as_of."""
    rows = _read('demand_history.csv')
    by = defaultdict(dict)
    for r in rows:
        d = dt.date.fromisoformat(r['order_date'])
        by[r['customer']][d] = by[r['customer']].get(d, 0) + int(r['quantity'])
    alld = sorted({dt.date.fromisoformat(r['order_date']) for r in rows})
    if as_of:
        alld = [d for d in alld if d <= as_of]
    first, last = alld[0], alld[-1]
    span = [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]
    return {c: [float(by[c].get(d, 0)) for d in span] for c in by}, span


def forecast_demand(ahead=14, as_of=None):
    """Point forecast plus a symmetric interval from residual spread."""
    series, span = demand_series(as_of)
    out = {}
    for cust, s in series.items():
        method, mae = select_method(s, ahead)
        fc = METHODS[method](s, ahead)
        fitted = METHODS[method](s[:-ahead] if len(s) > ahead else s, ahead)
        tail = s[-ahead:] if len(s) >= ahead else s
        resid = [y - f for y, f in zip(tail, fitted)]
        sd = (sum(r * r for r in resid) / max(1, len(resid))) ** 0.5
        out[cust] = dict(
            method=method, mae_by_method=mae,
            point=[round(v) for v in fc],
            low=[max(0, round(v - 1.28 * sd)) for v in fc],     # P10
            high=[round(v + 1.28 * sd) for v in fc],            # P90
            residual_sd=round(sd, 1),
            start=(span[-1] + dt.timedelta(days=1)).isoformat())
    return out


# ---------------------------------------------------------- lead times
def lead_time(window=120, as_of=None):
    """Empirical quantiles per lane. The planned figure is almost always optimistic."""
    rows = _read('lane_events.csv')
    by = defaultdict(list)
    for r in rows:
        d = dt.date.fromisoformat(r['order_date'])
        if as_of and d > as_of:
            continue
        by[r['lane']].append((d, int(r['actual_lead_days']), int(r['planned_lead_days'])))
    out = {}
    for lane, vals in by.items():
        vals.sort()
        recent = [v[1] for v in vals[-window:]]
        planned = vals[-1][2]
        recent.sort()
        q = lambda p: recent[min(len(recent) - 1, int(p * len(recent)))]
        out[lane] = dict(planned=planned, n=len(recent),
                         p50=q(0.50), p80=q(0.80), p95=q(0.95),
                         mean=round(sum(recent) / len(recent), 1),
                         worst=max(recent),
                         on_time_rate=round(sum(1 for v in recent if v <= planned + 2)
                                            / len(recent), 3))
    return out


# -------------------------------------------------------- disruptions
def disruption_rates(as_of=None):
    """How often each kind of event happens, and how long it lasts."""
    rows = _read('disruption_log.csv')
    rows = [r for r in rows
            if not as_of or dt.date.fromisoformat(r['date']) <= as_of]
    if not rows:
        return {}
    days = len({r['date'] for r in rows})
    first = min(dt.date.fromisoformat(r['date']) for r in rows)
    last = max(dt.date.fromisoformat(r['date']) for r in rows)
    span = max(1, (last - first).days + 1)
    by = defaultdict(list)
    for r in rows:
        by[r['type']].append(float(r['duration_days'] or 0))
    out = {}
    for k, v in by.items():
        # A disruption that runs for months is not an episode, it is a new
        # baseline. Averaging it in with week-long events makes the mean
        # meaningless, so sustained events are counted and reported apart.
        sustained = [d for d in v if d >= 90]
        episodic = [d for d in v if d < 90]
        out[k] = dict(
            events=len(v), span_days=span,
            per_90_days=round(len(v) * 90 / span, 2),
            mean_duration_days=round(sum(episodic) / len(episodic), 2) if episodic else 0.0,
            worst_duration_days=round(max(episodic), 2) if episodic else 0.0,
            sustained=len(sustained),
            sustained_days=round(max(sustained), 0) if sustained else 0)
    return out


def capacity_availability(as_of=None):
    rows = _read('production_history.csv')
    rows = [r for r in rows
            if (not as_of or dt.date.fromisoformat(r['date']) <= as_of)
            and r['reason'] != 'weekly shutdown']
    if not rows:
        return dict(mean=1.0, p10=1.0)
    av = sorted(1 - float(r['downtime_hours']) / 24 for r in rows)
    return dict(mean=round(sum(av) / len(av), 3),
                p10=round(av[int(0.10 * len(av))], 3),
                worst=round(av[0], 3), n=len(av))


# ---------------------------------------------------------- backtesting
def backtest(ahead=14, folds=8):
    """Rolling-origin comparison against two naive rules.

    A forecast that cannot beat 'same as last week' is not worth the code.
    """
    series, span = demand_series()
    out = {}
    for cust, s in series.items():
        hw_err, snaive_err, naive_err, n = 0.0, 0.0, 0.0, 0
        step = max(ahead, (len(s) - 4 * PERIOD) // folds)
        for f in range(folds):
            cut = len(s) - (folds - f) * step
            if cut < 4 * PERIOD:
                continue
            train, test = s[:cut], s[cut:cut + ahead]
            if len(test) < ahead:
                continue
            a, b, g = _fit_params(train, ahead)
            _, fc = holt_winters(train, ahead=ahead, alpha=a, beta=b, gamma=g)
            sn = [train[-PERIOD + (i % PERIOD)] for i in range(ahead)]
            nv = [train[-1]] * ahead
            for i in range(ahead):
                hw_err += abs(fc[i] - test[i])
                snaive_err += abs(sn[i] - test[i])
                naive_err += abs(nv[i] - test[i])
                n += 1
        if n:
            out[cust] = dict(folds=folds, points=n,
                             mae_holt_winters=round(hw_err / n, 1),
                             mae_seasonal_naive=round(snaive_err / n, 1),
                             mae_last_value=round(naive_err / n, 1),
                             beats_seasonal_naive_by=f'{(1 - hw_err / max(snaive_err, 1e-9)):.1%}')
    return out


if __name__ == '__main__':
    print('LEAD TIME, learned from 120 most recent shipments')
    for lane, v in lead_time().items():
        print(f"  {lane}: planned {v['planned']}  p50 {v['p50']}  p80 {v['p80']}  "
              f"p95 {v['p95']}  worst {v['worst']}  on-time {v['on_time_rate']:.0%}")
    print('\nDISRUPTION RATES')
    for k, v in disruption_rates().items():
        line = (f"  {k:10s} {v['events']:4d} events in {v['span_days']}d "
                f"({v['per_90_days']:.2f} per 90d), episodic mean "
                f"{v['mean_duration_days']:.1f}d, worst {v['worst_duration_days']:.0f}d")
        if v['sustained']:
            line += (f"  + {v['sustained']} sustained event(s) of up to "
                     f"{v['sustained_days']:.0f} days, excluded from the mean")
        print(line)
    print('\nCAPACITY AVAILABILITY', capacity_availability())
    print('\nDEMAND METHOD SELECTED BY BACKTEST, 14 days ahead, rolling origin')
    ser, _ = demand_series()
    for c, s in ser.items():
        m, mae = select_method(s)
        detail = '  '.join(f'{k} {v:.1f}' for k, v in sorted(mae.items(), key=lambda kv: kv[1]))
        print(f'  {c:5s} chose {m:15s} | MAE  {detail}')
