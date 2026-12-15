"""One app, three pages.

The ABC case page tells the project's story: allocation against naive rules,
money at risk, sensitivity. The network page takes any network as a workbook.
The watch page answers whether today is normal and whether anything is coming.
All three run off the same engines; none is a cut-down version of another.
"""
import streamlit as st


def main():
    st.set_page_config(page_title='Supply network digital twin', layout='wide')
    st.navigation([
        st.Page('page_abc.py', title='ABC case', default=True),
        st.Page('page_network.py', title='Any network'),
        st.Page('page_signals.py', title='Watch'),
    ]).run()
