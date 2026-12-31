"""One app, three pages.

Plan answers "what should we do about this?" - for the ABC case or for any
network you upload. Watch answers "is anything wrong today?". Ask is the
conversational front door to both: it lists today's issues and talks through
one of them. They are separate because they are different questions asked at
different moments, not because they run on different code.
"""
import streamlit as st


def main():
    st.set_page_config(page_title='Supply network digital twin', layout='wide')
    st.navigation([
        st.Page('page_plan.py', title='Plan', default=True),
        st.Page('page_signals.py', title='Watch'),
        st.Page('page_chat.py', title='Ask'),
    ]).run()
