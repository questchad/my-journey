import os

import streamlit as st
import yaml

# The picture beside the interviewer's chat messages: the mark from the QuestBridge logo.
# The path is relative to the folder the app runs from, like "config.yml" below.
INTERVIEWER_AVATAR = "assets/qb-avatar.svg"


@st.cache_data()
def load_config():
    """Read settings and prompts from config.yml. Cached, so the file is read once rather than on every rerun."""
    with open("config.yml") as f:
        config = yaml.safe_load(f)

    # The env var, if set, overrides debug mode for Cloud deployment.
    # Env vars are always text, and bool("False") is True in Python (any non-empty text counts as true),
    # so compare the text instead.
    debug_env_var = os.getenv("YOUR_STORY_DEBUG_MODE")
    if debug_env_var is not None:
        config["DEBUG"] = debug_env_var.strip().lower() in ("true", "1", "yes")

    return config


def show_title(text, font_size):
    """Show a centered title in the script font (Great Vibes, from Google Fonts)."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Great+Vibes&display=swap');
        </style>
        <div style="text-align: center; font-family: 'Great Vibes', cursive; font-size: {font_size}px; margin-top: -10px; margin-bottom: 25px;">
            {text}
        </div>
        """,
        unsafe_allow_html=True,
    )


def apply_app_styles():
    """CSS (styling) for every screen."""
    st.markdown(
        """
        <style>
        .stApp { background-color: #05182d }

        /* Hide leftovers from the previous screen.
           While Streamlit reruns the script, anything from the last run that hasn't been redrawn yet
           stays on the page, grayed out, and Streamlit marks it data-stale="true".
           Hiding those means the old screen disappears as soon as the new one starts drawing. */
        [data-stale="true"] { display: none !important; }

        /* Hide leftover chat bubbles from the last photo, in the interview's text chat.
           The rule above hides the leftover text inside a bubble. But Streamlit doesn't mark the bubble around
           the text, so its avatar would stay on screen, next to nothing, until the run ends.
           In words, this rule says: hide any chat message that does NOT contain (":has") something fresh.
           ".st-key-interview_chat" limits it to the container with key="interview_chat" in
           modules/interview_screen.py. */
        .st-key-interview_chat [data-testid="stChatMessage"]:not(:has([data-stale="false"])) { display: none; }
        </style>
        """,
        unsafe_allow_html=True,
    )
