"""Shared display helpers, so both pages format money and tables the same way."""
import pandas as pd
import streamlit as st


def short_money(x, cur='USD'):
    """A headline figure that fits in a metric tile. Exact value goes in the tooltip."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    sign = '-' if x < 0 else ''
    a = abs(x)
    if a >= 1_000_000:
        return f'{sign}{cur} {a/1_000_000:,.2f}M'
    if a >= 10_000:
        return f'{sign}{cur} {a/1_000:,.0f}K'
    return f'{sign}{cur} {a:,.0f}'


def exact_money(x, cur='USD'):
    try:
        return f'{cur} {float(x):,.0f}'
    except (TypeError, ValueError):
        return str(x)


def table(df, wide=(), decimals=0, **kwargs):
    """Thousands separators on every numeric column, and room for long text."""
    if not isinstance(df, pd.DataFrame):
        df = pd.DataFrame(df)
    fmt = {}
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            fmt[col] = '{:,.%df}' % decimals
    cfg = {c: st.column_config.TextColumn(c, width='large')
           for c in wide if c in df.columns}
    try:
        st.dataframe(df.style.format(fmt), hide_index=True, width='stretch',
                     column_config=cfg or None, **kwargs)
    except Exception:
        st.dataframe(df, hide_index=True, width='stretch', **kwargs)
