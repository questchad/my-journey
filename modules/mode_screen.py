"""The mode screen: the student chooses to chat with the interviewer by voice or by text."""
import streamlit as st

from modules.interview_screen import start_interview
from modules.utils import show_title


# CSS (styling) for this screen: make the two buttons big and chunky, since they're the only thing to do here.
# ".st-key-mode_buttons" limits these rules to the container with key="mode_buttons", below,
# so they can't affect buttons on other screens.
MODE_SCREEN_CSS = """
<style>
/* Taller, with a thicker border and rounder corners */
.st-key-mode_buttons button {
    min-height: 110px;
    border-width: 2px;
    border-radius: 20px;
}
/* Bigger, bolder words */
.st-key-mode_buttons button p {
    font-size: 26px;
    font-weight: 600;
}
/* A bigger icon to match */
.st-key-mode_buttons button [data-testid="stIconMaterial"] {
    font-size: 34px;
}
/* The chat icon fills its square, so it touches the words. The mic icon is narrow, with empty space built in
   on each side. A little room after the chat icon makes the two buttons match.
   ".st-key-text_chat_button" is the button with key="text_chat_button", below. */
.st-key-text_chat_button [data-testid="stIconMaterial"] {
    margin-right: 6px;
}
</style>
"""


def show_mode_screen(config):
    st.markdown(MODE_SCREEN_CSS, unsafe_allow_html=True)
    show_title("My Journey", font_size=124)
    st.markdown(
        '<div style="text-align: center; font-size: 22px">How would you like to chat?</div>',
        unsafe_allow_html=True,
    )
    st.space(size="large")

    # A horizontal container places its contents side by side, instead of stacked.
    # ":material/...:" names an icon from Google's Material set, which is built into Streamlit.
    # The key lets the CSS above target these two buttons only.
    with st.container(horizontal=True, horizontal_alignment="center", gap="medium", key="mode_buttons"):
        voice_clicked = st.button("Voice chat", icon=":material/mic:", width=260)
        text_clicked = st.button("Text chat", icon=":material/chat:", width=260, key="text_chat_button")

    if voice_clicked or text_clicked:
        # start_interview() saves the choice and moves to the interview screen. The rerun then draws that screen.
        start_interview("voice" if voice_clicked else "text", config)
        st.rerun()
