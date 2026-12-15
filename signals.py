"""External risk sensing: free, keyless public sources.

The twin's detector watches ABC's own data and notices when a day stops
looking normal.  It cannot see a typhoon forming near the load port, because
nothing in ABC's ERP knows about typhoons.  This module is the other half:
it watches the world and produces the same kind of record the internal
detector does.

Design rules, deliberately conservative:

  1. Output matches the schema of data/disruption_log.csv exactly, so the
     forecast and detection layers consume it with no changes.
  2. Nothing here triggers an action.  It produces a WATCHLIST a human reads.
     News is noisy; a model that re-planned on a headline would be worse
     than no model.
  3. Every record keeps its source URL.  A signal you cannot trace is a
     rumour, not data.
  4. A source that fails is skipped and reported, never faked.

Sources used, all free and none needing a key:

  IMF PortWatch            daily chokepoint transits, AIS-derived (IMF + Oxford)
  USGS FDSN event service   earthquakes, worldwide, updated within minutes
  Nager.Date                public holidays, i.e. planned factory shutdowns
  GDELT DOC 2.0             news in 65 languages, rolling 3-month window
  ReliefWeb                 UN OCHA disaster and crisis reporting
  NWS (api.weather.gov)     US weather alerts (US destinations only)

Run:  py signals.py            live
      py signals.py --demo     offline, with sample records, to see the shape
"""
import argparse, csv, datetime as dt, json, math, os, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
OUT = os.path.join(DATA, 'external_signals.csv')
UA = 'ABC-digital-twin/1.0 (IIM Udaipur industry project; contact: your.email@example.com)'
TIMEOUT = 25

# ---------------------------------------------------------------- watch list
# REPLACE THESE with the real coordinates of your supplier, ports and plant.
# Radii are deliberately generous: a quake 200 km from a port still closes it.
WATCH = [
    dict(name='Supplier region',   lat=31.23,  lon=121.47, km=300, kind='supply',
         why='Tier-1 component supplier and its sub-suppliers'),
    dict(name='Load port',         lat=29.87,  lon=121.54, km=150, kind='logistics',
         why='Where the 20-day lane starts'),
    dict(name='Discharge port',    lat=19.08,  lon=72.88,  km=150, kind='logistics',
         why='Where the lane ends'),
    dict(name='ABC plant',         lat=12.97,  lon=77.59,  km=120, kind='capacity',
         why='Assembly site'),
]

# ---------------------------------------------------------------- news rules
# Each rule maps a phrase to the disruption type the twin already models.
# Kept blunt on purpose: a clever classifier here would be unauditable.
NEWS_RULES = [
    ('logistics', 0.9, ['port closure', 'port strike', 'port congestion', 'berth backlog',
                        'canal closure', 'shipping suspended', 'terminal shutdown']),
    ('logistics', 0.6, ['container shortage', 'vessel delay', 'blank sailing',
                        'customs delay', 'rail strike', 'trucking strike']),
    ('supply',    0.9, ['factory fire', 'plant explosion', 'supplier shutdown',
                        'production halted', 'force majeure']),
    ('supply',    0.6, ['component shortage', 'chip shortage', 'export ban',
                        'export restriction', 'raw material shortage']),
    ('capacity',  0.7, ['labour strike', 'labor strike', 'power outage',
                        'electricity rationing', 'water shortage']),
    ('demand',    0.5, ['order surge', 'demand spike', 'panic buying']),
]

FIELDS = ['date', 'type', 'scope', 'severity', 'duration_days',
          'source_system', 'description', 'confidence', 'url']


# ---------------------------------------------------------------- helpers
def _get(url, parse_json=True):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read().decode('utf-8', 'replace')
    if not parse_json:
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Some APIs (GDELT among them) answer a bad query with plain text and
        # HTTP 200. Treating that as "no results" would hide a broken query.
        raise ValueError(f'not JSON from {url[:60]}...: {raw[:160]!r}')


def _km(lat1, lon1, lat2, lon2):
    """Great-circle distance, kilometres."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def _near(lat, lon):
    """Which watch point this falls inside, if any."""
    best = None
    for w in WATCH:
        d = _km(lat, lon, w['lat'], w['lon'])
        if d <= w['km'] and (best is None or d < best[1]):
            best = (w, d)
    return best


def _row(date, kind, scope, severity, days, system, desc, conf, url):
    return dict(date=date, type=kind, scope=scope, severity=round(severity, 2),
                duration_days=days, source_system=system,
                description=desc[:300], confidence=round(conf, 2), url=url)


# ---------------------------------------------------------------- USGS
def usgs(days=7, min_mag=5.0):
    """Earthquakes near a watch point. Keyless, public domain."""
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    q = urllib.parse.urlencode(dict(format='geojson', starttime=since,
                                    minmagnitude=min_mag, orderby='time'))
    data = _get('https://earthquake.usgs.gov/fdsnws/event/1/query?' + q)
    out = []
    for f in data.get('features', []):
        p = f.get('properties') or {}
        g = (f.get('geometry') or {}).get('coordinates') or []
        if len(g) < 2:
            continue
        lon, lat = g[0], g[1]          # GeoJSON is longitude first
        hit = _near(lat, lon)
        if not hit:
            continue
        w, d = hit
        mag = p.get('mag') or 0
        # severity: M5 barely matters, M7+ closes things for weeks
        sev = max(0.0, min(1.0, (mag - 4.5) / 2.5))
        when = dt.datetime.fromtimestamp((p.get('time') or 0) / 1000, tz=dt.timezone.utc).date().isoformat()
        out.append(_row(when, w['kind'], w['name'], sev,
                        max(1, int(sev * 21)), 'USGS FDSN',
                        f"M{mag} earthquake, {int(d)} km from {w['name']}: {p.get('place')}",
                        0.95, p.get('url') or ''))
    return out


# ---------------------------------------------------------------- GDELT
def gdelt(timespan='7d', per_query=40):
    """News matching the disruption rules. Keyless; 65 languages."""
    out, seen = [], set()
    for kind, weight, phrases in NEWS_RULES:
        query = '(' + ' OR '.join(f'"{p}"' for p in phrases) + ')'
        q = urllib.parse.urlencode(dict(query=query, mode='artlist', format='json',
                                        maxrecords=per_query, timespan=timespan,
                                        sort='datedesc'))
        try:
            data = _get('https://api.gdeltproject.org/api/v2/doc/doc?' + q)
        except Exception as e:
            print(f'  gdelt {kind}: {e}', file=sys.stderr)
            continue
        for a in (data.get('articles') or []):
            url = a.get('url') or ''
            if not url or url in seen:
                continue
            seen.add(url)
            title = (a.get('title') or '').strip()
            raw = (a.get('seendate') or '')[:8]
            when = f'{raw[0:4]}-{raw[4:6]}-{raw[6:8]}' if len(raw) == 8 else dt.date.today().isoformat()
            # scope is unknown from a headline: that is stated, not guessed
            out.append(_row(when, kind, 'unlocated', weight * 0.5, 0,
                            'GDELT DOC 2.0', title, weight * 0.4, url))
    return out


# ---------------------------------------------------------------- ReliefWeb
def reliefweb(limit=30):
    """UN OCHA disaster reporting. Free; asks for an appname, no key."""
    q = urllib.parse.urlencode({
        'appname': 'abc-digital-twin',
        'profile': 'list',
        'limit': limit,
        'sort[]': 'date:desc',
    })
    data = _get('https://api.reliefweb.int/v1/disasters?' + q)
    out = []
    for d in (data.get('data') or []):
        f = d.get('fields') or {}
        name = f.get('name') or ''
        when = ((f.get('date') or {}).get('created') or '')[:10] or dt.date.today().isoformat()
        out.append(_row(when, 'logistics', 'unlocated', 0.4, 0,
                        'ReliefWeb', name, 0.5, f.get('url') or ''))
    return out


# ---------------------------------------------------------------- NWS
def nws(area='CA'):
    """US National Weather Service alerts. Keyless. Only if you ship to the US."""
    data = _get(f'https://api.weather.gov/alerts/active?area={area}')
    out = []
    for feat in (data.get('features') or []):
        p = feat.get('properties') or {}
        sev = {'Extreme': 1.0, 'Severe': 0.7, 'Moderate': 0.4}.get(p.get('severity'), 0.2)
        out.append(_row((p.get('effective') or '')[:10] or dt.date.today().isoformat(),
                        'logistics', f'US-{area}', sev, 1, 'NWS api.weather.gov',
                        p.get('headline') or p.get('event') or '', 0.8, p.get('id') or ''))
    return out


# ---------------------------------------------------------------- PortWatch
# IMF PortWatch: AIS-derived daily port calls and chokepoint transits, built
# by the IMF with Oxford.  Free, no key, no sign-up.  This is the only source
# here that measures the physical flow rather than reporting on it.
#
# Caveat worth stating: transits are published with a multi-day lag, so the
# newest row is the most recent SETTLED day, not today.  Treat it as a trend,
# never as a live count.
PW_BASE = ('https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/'
           'services/Daily_Chokepoints_Data/FeatureServer/0/query')

# Chokepoints that sit on an ABC lane. Names must match PortWatch's own.
WATCH_CHOKEPOINTS = ['Suez Canal', 'Bab el-Mandeb Strait', 'Strait of Malacca']

PW_DROP = 0.25          # flag when recent transits fall this far below baseline


def _pw_fields(rows):
    """PortWatch field names are not guaranteed; find them rather than assume."""
    if not rows:
        return None, None, None
    keys = list(rows[0].keys())
    low = {k.lower(): k for k in keys}
    name = next((low[k] for k in low if 'portname' in k or 'chokepoint' in k or k == 'name'), None)
    date = next((low[k] for k in low if k in ('date', 'day') or k.endswith('date')), None)
    count = next((low[k] for k in low
                  if 'n_total' in k or 'vessel' in k or 'transit' in k or 'calls' in k), None)
    return name, date, count


def portwatch(days=60):
    """Chokepoint transit counts, flagged when they fall below their own baseline."""
    since = dt.date.today() - dt.timedelta(days=days)
    # The date field's name is discovered from the rows, not assumed, so the
    # server-side filter is left open and the window is applied client-side.
    # Chokepoint data is small (~30 rows a day), so this costs little.
    q = urllib.parse.urlencode({'where': '1=1', 'outFields': '*',
                                'outSR': '4326', 'f': 'json',
                                'resultRecordCount': 2000,
                                'orderByFields': 'OBJECTID DESC'})
    data = _get(PW_BASE + '?' + q)
    feats = data.get('features') or []
    rows = [f.get('attributes') or {} for f in feats]
    if not rows:
        return []

    kname, kdate, kcount = _pw_fields(rows)
    if not all((kname, kdate, kcount)):
        print(f'  portwatch: unrecognised fields {list(rows[0].keys())[:12]}', file=sys.stderr)
        return []

    series = {}
    for r in rows:
        nm = r.get(kname)
        if nm not in WATCH_CHOKEPOINTS:
            continue
        raw, val = r.get(kdate), r.get(kcount)
        if raw is None or val is None:
            continue
        when = (dt.datetime.fromtimestamp(raw / 1000, tz=dt.timezone.utc).date() if isinstance(raw, (int, float))
                else dt.date.fromisoformat(str(raw)[:10]))
        if when < since:
            continue
        series.setdefault(nm, []).append((when, float(val)))

    out = []
    for nm, pts in series.items():
        pts.sort()
        if len(pts) < 21:
            continue
        recent = [v for _, v in pts[-7:]]
        base = [v for _, v in pts[:-7]]
        r_mean = sum(recent) / len(recent)
        b_mean = sum(base) / len(base)
        if b_mean <= 0:
            continue
        drop = 1.0 - (r_mean / b_mean)
        if drop < PW_DROP:
            continue
        sev = max(0.0, min(1.0, drop / 0.6))
        out.append(_row(pts[-1][0].isoformat(), 'logistics', nm, sev,
                        max(1, int(sev * 30)), 'IMF PortWatch',
                        f'Transits {drop*100:.0f}% below the {len(base)}-day baseline '
                        f'({r_mean:.0f} vs {b_mean:.0f} vessels a day)',
                        0.85, 'https://portwatch.imf.org/'))
    return out


# ---------------------------------------------------------------- holidays
# Factories stop for public holidays, and a planner who forgets Chinese New
# Year is short three weeks later. Nager.Date is free and needs no key.
WATCH_COUNTRIES = {'CN': 'Supplier country', 'IN': 'Plant country'}
HOLIDAY_HORIZON = 45


def holidays(horizon=HOLIDAY_HORIZON):
    today = dt.date.today()
    out = []
    for cc, label in WATCH_COUNTRIES.items():
        for year in {today.year, (today + dt.timedelta(days=horizon)).year}:
            try:
                data = _get(f'https://date.nager.at/api/v3/PublicHolidays/{year}/{cc}')
            except Exception as e:
                print(f'  holidays {cc} {year}: {e}', file=sys.stderr)
                continue
            for h in data:
                when = dt.date.fromisoformat(h['date'])
                ahead = (when - today).days
                if not 0 <= ahead <= horizon:
                    continue
                out.append(_row(h['date'], 'capacity', label, 0.5, 1,
                                'Nager.Date',
                                f"{h.get('localName') or h.get('name')} in {ahead} days "
                                f"\u2014 assume no production",
                                0.9, 'https://date.nager.at/'))
    return out


# ---------------------------------------------------------------- demo
def demo():
    t = dt.date.today()
    return [
        _row((t - dt.timedelta(days=2)).isoformat(), 'logistics', 'Load port', 0.72, 11,
             'GDELT DOC 2.0', 'Berth backlog builds at major export terminal', 0.45,
             'https://example.com/a'),
        _row((t - dt.timedelta(days=4)).isoformat(), 'supply', 'Supplier region', 0.88, 18,
             'USGS FDSN', 'M6.2 earthquake, 140 km from Supplier region', 0.95,
             'https://example.com/b'),
        _row((t - dt.timedelta(days=1)).isoformat(), 'capacity', 'unlocated', 0.35, 0,
             'GDELT DOC 2.0', 'Power rationing reported in manufacturing province', 0.28,
             'https://example.com/c'),
    ]


# ---------------------------------------------------------------- run
SOURCES = [('PortWatch', portwatch), ('USGS', usgs), ('Holidays', holidays),
           ('GDELT', gdelt), ('ReliefWeb', reliefweb)]


def collect(use_demo=False):
    if use_demo:
        return demo(), []
    rows, failed = [], []
    for name, fn in SOURCES:
        try:
            got = fn()
            rows.extend(got)
            print(f'  {name:12s} {len(got):4d} signals')
        except Exception as e:
            failed.append((name, str(e)))
            print(f'  {name:12s} FAILED  {e}')
    return rows, failed


def write(rows):
    os.makedirs(DATA, exist_ok=True)
    rows = sorted(rows, key=lambda r: (r['date'], -r['confidence']), reverse=True)
    with open(OUT, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return OUT


def watchlist(rows, floor=0.40):
    """What a human should actually look at. Everything else stays in the file."""
    keep = [r for r in rows
            if r['confidence'] >= floor and r['scope'] != 'unlocated']
    return sorted(keep, key=lambda r: -(r['confidence'] * r['severity']))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--demo', action='store_true', help='offline sample, no network')
    a = ap.parse_args()

    print('Collecting external signals')
    rows, failed = collect(a.demo)
    path = write(rows)
    print(f'\n{len(rows)} signals written to {path}')

    wl = watchlist(rows)
    print(f'\nWatchlist ({len(wl)} located, confidence >= 0.40):')
    if not wl:
        print('  nothing located near a watch point')
    for r in wl[:12]:
        print(f"  {r['date']}  {r['type']:10s} {r['scope']:16s} "
              f"sev {r['severity']:.2f} conf {r['confidence']:.2f}  {r['description'][:70]}")

    print('\nUnlocated news signals are kept in the file but stay off the watchlist:')
    print('  a headline with no place cannot be tied to this supply chain.')
    if failed:
        print('\nSources that failed (nothing was invented for them):')
        for n, e in failed:
            print(f'  {n}: {e}')


if __name__ == '__main__':
    main()
