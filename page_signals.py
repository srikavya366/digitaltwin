"""Watch page: is today normal, and is anything coming?

Two halves, deliberately separate.

  Internal  the detector reads ABC's own data and says whether today looks
            like a normal day. High confidence, located by definition, but
            it only moves once a disruption has reached our numbers.

  External  free public sources that watch the world. Lower confidence and
            often unlocated, but they can move before our own data does.

Neither half triggers anything. This page is a watchlist a human reads.
"""
import datetime as dt
import os

import pandas as pd
import streamlit as st

import ui

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
SIGNALS_CSV = os.path.join(DATA, 'external_signals.csv')

st.title('Watch')
st.caption('Is today normal, and is anything on its way? Nothing on this page '
           'acts on its own — it is a watchlist for a person.')


# ------------------------------------------------------------- internal
def _data_stamp():
    """Changes whenever the history is regenerated, so the cache cannot go stale."""
    names = ('demand_history.csv', 'eta_updates.csv', 'history_manifest.json')
    return tuple(os.path.getmtime(os.path.join(DATA, n)) if os.path.exists(os.path.join(DATA, n)) else 0
                 for n in names)


@st.cache_data(show_spinner='Training the detector on normal days…')
def _detect(stamp):
    import detect
    days, errs, flags, results, det = detect.run(verbose=False)
    ok = detect.normal_mask(len(days))
    fa = sum(1 for i in range(len(days)) if ok[i] and flags[i])
    return (
        [dict(Episode=r['name'], Begins=r['start'].isoformat(),
              Detected=(r['detected_on'].isoformat() if r['detected_on'] else 'missed'),
              **{'Lag (days)': r['lag'] if r['lag'] is not None else None})
         for r in results],
        dict(train=sum(ok), total=len(days), fa=fa,
             fa_pct=100.0 * fa / max(1, sum(ok)),
             variance=det.explained,
             last_date=days[-1].isoformat(), last_flag=bool(flags[-1])),
    )


st.subheader('Internal detector')
st.caption('Fifteen daily signals from our own data, reduced to two principal '
           'components. A day is flagged when it cannot be reconstructed.')

try:
    rows, meta = _detect(_data_stamp())
except Exception as e:
    st.error(f'The detector could not run: {e}')
    st.caption('Run `py history.py` first — the detector needs the files in data/.')
else:
    c = st.columns(4)
    c[0].metric('Last day scored', meta['last_date'])
    c[1].metric('Status', 'Something is off' if meta['last_flag'] else 'Normal')
    c[2].metric('False alarms', f"{meta['fa_pct']:.2f}%",
                help=f"{meta['fa']} flagged days out of {meta['train']} normal ones")
    c[3].metric('Variance explained', f"{meta['variance']:.0%}")

    if meta['last_flag']:
        st.warning('The most recent scored day does not look normal. '
                   'Check the plan before relying on it.')

    st.markdown(f'**How it performed on the {len(rows)} known episodes**')
    ui.table(pd.DataFrame(rows))
    caught = [r for r in rows if r['Lag (days)'] is not None]
    if caught:
        mean_lag = sum(r['Lag (days)'] for r in caught) / len(caught)
        running = [r for r in caught if (r['Lag (days)'] or 0) <= 7]
        st.caption(
            f'{len(caught)} of {len(rows)} have an alarm, mean lag {mean_lag:.1f} days, '
            f'but only {len(running)} were flagged within a week of starting. Origin '
            'events (a factory or terminal closing) show at once; lane events (a canal, '
            'a reroute) reach our numbers only when late ships arrive. The dates are '
            'real, the operational data around them is simulated, so read this as a '
            'sanity check rather than a claim about live performance.')

st.divider()

# ------------------------------------------------------------- external
st.subheader('External signals')
st.caption('Free public sources: IMF PortWatch, USGS, public holidays, GDELT, '
           'ReliefWeb. None needs an API key.')

col_a, col_b = st.columns([1, 3])
with col_a:
    refresh = st.button('Fetch live signals', width='stretch')
    demo = st.button('Load sample instead', width='stretch',
                     help='Offline sample records, to see the shape without network access')

if refresh or demo:
    import signals
    with st.spinner('Calling the public sources…'):
        try:
            got, failed = signals.collect(use_demo=demo)
            signals.write(got)
            st.session_state['sig_failed'] = failed
        except Exception as e:
            st.error(f'Collection failed: {e}')

failed = st.session_state.get('sig_failed') or []
if failed:
    st.warning('Sources that did not answer (nothing was invented for them): '
               + ', '.join(n for n, _ in failed))

if not os.path.exists(SIGNALS_CSV):
    st.info('No signals collected yet. Use **Fetch live signals**, or '
            '**Load sample instead** if this machine has no internet access.')
else:
    df = pd.read_csv(SIGNALS_CSV)
    age = dt.datetime.now() - dt.datetime.fromtimestamp(os.path.getmtime(SIGNALS_CSV))
    hours = age.total_seconds() / 3600
    st.caption(f'{len(df)} signals, collected '
               + ('just now' if hours < 1 else f'{hours:.0f} hours ago')
               + '. Anything older than a day should be refreshed.')

    floor = st.slider('Minimum confidence', 0.0, 1.0, 0.40, 0.05,
                      help='News signals are capped at low confidence on purpose. '
                           'PortWatch and USGS sit high.')
    located_only = st.checkbox(
        'Located signals only', value=True,
        help='A headline with no place cannot be tied to this supply chain.')

    view = df[df['confidence'] >= floor]
    if located_only:
        view = view[view['scope'] != 'unlocated']
    view = view.assign(rank=view['confidence'] * view['severity']) \
               .sort_values('rank', ascending=False).drop(columns='rank')

    if view.empty:
        st.success('Nothing on the watchlist at this confidence level.')
    else:
        st.markdown(f'**Watchlist — {len(view)} signals**')
        ui.table(view[['date', 'type', 'scope', 'severity', 'confidence',
                       'source_system', 'description', 'url']],
                 wide=('description', 'url'), decimals=2)

    with st.expander('Everything collected, including unlocated news'):
        ui.table(df, wide=('description', 'url'), decimals=2)

st.divider()
st.caption(
    'Why these are kept apart: the internal detector is high-confidence and '
    'always located, but only moves once a disruption has reached our numbers. '
    'External sources are noisier, yet can move first. The Suez blockage took the '
    'internal detector 33 days, because the lane is 20 days long; a news item was '
    'available the same week it happened.')
