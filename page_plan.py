"""The planning page. One page, two ways to get a network into it.

The ABC case IS a network - the generic engine solves it from a workbook and
returns the same 1,451 / 798 / 1,884. Splitting them into two pages exposed
an implementation detail (two engines) as a navigation choice, which is not
the user's problem. So the choice moved to the top of the sidebar.

Two engines still exist and still agree, which is a verification asset. That
belongs in the documentation, not in the menu.
"""
import os

import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))

ABC = 'The ABC case'
OWN = 'Upload your own network'

st.sidebar.title('Plan')
choice = st.sidebar.radio(
    'Which network?', [ABC, OWN],
    help='The ABC case is one particular network, already loaded, with the full '
         'set of comparisons. Uploading your own runs the general engine, which '
         'handles any structure but has no case-specific benchmarks.')

if choice == OWN:
    st.sidebar.caption(
        'Running the general engine. **Better than a simple rule?** and '
        '**How sure are we?** are built around the ABC case and are not shown here.')

st.sidebar.divider()

page = 'page_abc.py' if choice == ABC else 'page_network.py'
path = os.path.join(HERE, page)
with open(path, encoding='utf-8') as fh:
    source = fh.read()

# Compiled with the real filename so a traceback still points at the right line.
exec(compile(source, path, 'exec'), {'__name__': '__main__', '__file__': path})
