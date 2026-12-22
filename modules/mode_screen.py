"""The mode screen: the student chooses to chat with the interviewer by voice or by text."""
import streamlit as st

from modules.interview_screen import start_interview
from modules.utils import show_title


def show_mode_screen(config):
    show_title("My Journey", font_size=124)
    st.markdown(
        '<div style="text-align: center; font-size: 22px">How would you like to chat?</div>',
        unsafe_allow_html=True,
    )
    st.space(size="large")

    # A horizontal container places its contents side by side, instead of stacked.
    # ":material/...:" names an icon from Google's Material set, which is built into Streamlit.
    with st.container(horizontal=True, horizontal_alignment="center", gap="medium"):
        voice_clicked = st.button("Voice chat", icon=":material/mic:", width=200)
        text_clicked = st.button("Text chat", icon=":material/chat:", width=200)

    if voice_clicked or text_clicked:
        # start_interview() saves the choice and moves to the interview screen. The rerun then draws that screen.
        start_interview("voice" if voice_clicked else "text", config)
        st.rerun()
