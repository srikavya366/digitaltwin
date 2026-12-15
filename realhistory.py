"""Real disruption events, modelled ABC response.

Two honest halves, and the split should be stated in any presentation:

  REAL       the event timeline. When each disruption started, how long it
             lasted, how hard it hit. Taken from public reporting, each with
             a source below.

  MODELLED   ABC's operational response to it. Orders, receipts, production,
             inventory, quality. No public source knows what ABC's plant
             built that week, so this is generated.

That makes the disruption BASE RATES real measurements rather than invented
ones, which is the number most likely to be challenged in a review.

The generator is history.py, unchanged. This module only decides the span
and the episode timeline, writes a manifest, and lets history.py do the work
through its own balance equations — so inventory still ties out and the
thirteen signals stay correlated the way the physics requires.

    py realhistory.py              2021-01-01 to today, real episodes
    py realhistory.py --synthetic  back to the original invented year
"""
import argparse, datetime as dt, json, os, sys

import history as H

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
MANIFEST = os.path.join(DATA, 'history_manifest.json')
PROVENANCE = os.path.join(DATA, 'PROVENANCE.md')

START = dt.date(2021, 1, 1)

# ---------------------------------------------------------------- events
# Each entry is a real, publicly reported disruption on or near a container
# lane out of Asia. 'kind' maps it onto the mechanism history.py models.
# Severity ranges are read from the reporting cited and are approximations,
# not measurements: say so rather than implying precision nobody has.
REAL_EVENTS = [
    dict(name='Suez Canal blockage (Ever Given)',
         kind='logistics', start='2021-03-23', days=32, extra_lead=(6, 14),
         source='https://en.wikipedia.org/wiki/2021_Suez_Canal_obstruction',
         note='Canal blocked 23-29 March 2021, six days and seven hours. Over 430 '
              'vessels queued; congestion effects ran for weeks afterwards.'),
    dict(name='Yantian port closure',
         kind='logistics', start='2021-05-25', days=30, extra_lead=(10, 16),
         source='https://fortune.com/2021/06/18/guangzhou-covid-cases-shipping-delays-suez-canal/',
         note='Operations suspended after a COVID outbreak; partial closure ran over '
              'two weeks. Maersk reported delays of up to 16 days.'),
    dict(name='Vietnam factory closures',
         kind='supply', start='2021-07-01', days=60, short=(0.20, 0.50),
         source='https://www.freightwaves.com/news/2021s-top-shipping-stories-from-ever-given-to-epic-california-port-pileup',
         note='An outbreak closed factories in Vietnam from July 2021. Modelled as '
              'confirmed orders arriving short rather than cancelled.'),
    dict(name='Ningbo Meishan terminal closure',
         kind='logistics', start='2021-08-11', days=16, extra_lead=(5, 11),
         source='https://www.freightwaves.com/news/2021s-top-shipping-stories-from-ever-given-to-epic-california-port-pileup',
         note='Partial closure of the port of Ningbo in August 2021.'),
    dict(name='Baltimore Key Bridge collapse',
         kind='logistics', start='2024-03-26', days=70, extra_lead=(4, 12),
         source='https://www.spglobal.com/market-intelligence/en/news-insights/research/spectacle-of-shipping-disruptions-overshadows-manageable-impac',
         note='Most of the port of Baltimore\'s marine terminals closed after the Key '
              'Bridge collapsed. Cargo rerouted and arrived delayed rather than lost.'),
    dict(name='China rare-earth export controls, first wave',
         kind='supply', start='2025-04-04', days=90, short=(0.25, 0.55),
         source='https://www.csis.org/analysis/rare-earth-export-restrictions-one-year-later',
         note='China restricted exports of seven heavy rare earth elements and permanent '
              'magnets. Within weeks automakers in the US, Europe and Japan reported '
              'disruptions that threatened to halt production. A 90-day truce followed. '
              'Modelled as licensing delay cutting delivered quantities, not cancelling orders.'),
    dict(name='China export controls, second wave',
         kind='supply', start='2025-10-09', days=21, short=(0.30, 0.60),
         source='https://www.iea.org/reports/global-critical-minerals-outlook-2026',
         note='Stricter controls as the truce ended, adding a foreign direct product rule. '
              'The October package reached lithium-battery and graphite-anode materials, '
              'which is why it belongs in a battery-pack model. Suspended for one year '
              'from 30 October 2025.'),
    dict(name='Shenzhen lockdown',
         kind='logistics', start='2022-03-14', days=12, extra_lead=(5, 12),
         source='https://www.freightwaves.com/news/what-china-covid-spike-massive-lockdowns-mean-to-shipping',
         note='Shenzhen, the third largest container port, locked down 14-20 March 2022, '
              'closing factories. Effects ran past the reopening.'),
    dict(name='Shanghai lockdown, port congestion',
         kind='logistics', start='2022-03-28', days=80, extra_lead=(8, 20),
         source='https://safety4sea.com/wp-content/uploads/2022/05/Windward-LA-and-China-Congestion-Analysis-2022_05.pdf',
         note='Partial lockdown became full city-wide on 5 April 2022; strictest measures '
              'lifted around 1 June. Trucking restricted and drivers barred from lockdown '
              'zones, so the constraint was landside, not berths.'),
    dict(name='Shanghai lockdown, factory output',
         kind='supply', start='2022-04-05', days=57, short=(0.25, 0.60),
         source='https://fortune.com/2022/05/27/covid-supply-chain-crisis-shanghai-lockdown-delay-los-angeles-long-beach-oakland-port/',
         note='Factories closed as workers stayed home and could not get parts. '
              '260,000 TEU of export cargo went unshipped from Shanghai in April alone. '
              'Modelled alongside the congestion entry because the lockdown hit both '
              'production and movement.'),
    dict(name='Red Sea diversions',
         kind='logistics', start='2023-12-15', days=400, extra_lead=(10, 14),
         source='https://lot.dhl.com/container-shipping-turned-upside-down-by-red-sea-crisis/',
         note='Sustained rerouting around the Cape of Good Hope from December 2023. '
              'Lead-time penalty reflects the longer routing, not a one-off delay.'),
]

# Deliberately absent: a demand episode. Public sources carry supply and
# logistics events; nothing external tells you a customer brought a model
# launch forward. Demand keeps only its background rhythm and noise, which
# is the honest position and matches what the external-signal layer can see.


def _episodes(start, days):
    """Map real dates onto day offsets, dropping anything outside the span."""
    out = []
    for e in REAL_EVENTS:
        d0 = dt.date.fromisoformat(e['start'])
        off = (d0 - start).days
        if off >= days:
            continue
        length = e['days']
        if off < 0:                       # started before the span
            length += off
            off = 0
        if length <= 0:
            continue
        length = min(length, days - off)
        ep = dict(name=e['name'], kind=e['kind'], start=off, length=length,
                  note=e['note'])
        for k in ('extra_lead', 'short', 'uplift', 'downtime'):
            if k in e:
                ep[k] = list(e[k])
        out.append(ep)
    return out


def write_provenance(start, days, eps, mode):
    os.makedirs(DATA, exist_ok=True)
    end = start + dt.timedelta(days=days - 1)
    lines = [
        '# Where this history came from',
        '',
        f'Span: {start.isoformat()} to {end.isoformat()} ({days} days). Mode: **{mode}**.',
        '',
        '## What is real',
        '',
        'The event timeline only: when each disruption began, how long it ran, and '
        'roughly how hard it hit. Severity ranges are approximations read from the '
        'reporting cited, not measurements.',
        '',
        '| Event | Starts | Days | Type | Source |',
        '| --- | --- | --- | --- | --- |',
    ]
    for e in eps:
        when = (start + dt.timedelta(days=e['start'])).isoformat()
        src = next((r['source'] for r in REAL_EVENTS if r['name'] == e['name']), '')
        lines.append(f"| {e['name']} | {when} | {e['length']} | {e['kind']} | {src} |")
    lines += [
        '',
        '## What is modelled',
        '',
        "Every operational number: orders, receipts, production, quality, inventory. "
        "No public source knows what ABC's plant built in a given week, so these are "
        "generated by `history.py` from a fixed seed.",
        '',
        'They are **simulated, not random**. Each stream is drawn through the same '
        'balance equations the engine uses, so inventory ties out against receipts '
        'and consumption and the thirteen detector signals stay correlated the way '
        'the physics requires. Drawing each field independently from its own mean '
        'and standard deviation would break those identities, and the detector '
        'would flag the result as anomalous.',
        '',
        '## What this buys',
        '',
        'The disruption base rates the forecast layer reports are now measured off '
        'a real event timeline rather than an invented one. That is the figure most '
        'likely to be challenged, and it now has sources behind it.',
        '',
        '## What is still absent',
        '',
        'No demand episode. Public sources carry supply and logistics events; none '
        'tells you a customer pulled a launch forward. Demand keeps its background '
        'rhythm and noise only.',
    ]
    with open(PROVENANCE, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return PROVENANCE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--synthetic', action='store_true',
                    help='remove the manifest and go back to the invented year')
    ap.add_argument('--start', default=START.isoformat())
    ap.add_argument('--end', default=dt.date.today().isoformat(),
                    help="last day to generate; defaults to today, so 'today' is "
                         "simulated by the same documented process as the rest")
    a = ap.parse_args()

    if a.synthetic:
        if os.path.exists(MANIFEST):
            os.remove(MANIFEST)
            print('Manifest removed.')
        for mod in list(sys.modules):
            if mod == 'history':
                del sys.modules[mod]
        import history as H2
        H2.build()
        print(f'Rebuilt the invented year: {H2.START} for {H2.DAYS} days.')
        return

    start = dt.date.fromisoformat(a.start)
    end = dt.date.fromisoformat(a.end)
    days = (end - start).days + 1
    if days < 400:
        sys.exit('Span too short to learn from; use at least a year.')

    eps = _episodes(start, days)
    os.makedirs(DATA, exist_ok=True)
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(dict(start=start.isoformat(), days=days, episodes=eps,
                       mode='real-event',
                       note='Event timeline from public reporting; operational '
                            'response generated. See data/PROVENANCE.md.'),
                  f, indent=2)

    # Reload so history picks the manifest up, then generate.
    import importlib
    importlib.reload(H)
    H.build()

    path = write_provenance(start, days, eps, 'real-event')
    print(f'Generated {days} days, {start} to {end}.')
    print(f'{len(eps)} real episodes placed:')
    for e in eps:
        when = (start + dt.timedelta(days=e['start'])).isoformat()
        print(f"  {when}  {e['kind']:10s} {e['length']:4d}d  {e['name']}")
    print(f'\nProvenance written to {path}')
    print('Now re-run: py forecast.py, py detect.py, py daily.py')


if __name__ == '__main__':
    main()
