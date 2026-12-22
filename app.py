"""My Journey: a conversation, by voice or text, about photos of things that matter to a student. See DESIGN-DOC.md.

The app has four screens, called stages. st.session_state["stage"] holds the current one:
  1. "upload":    the student uploads up to 3 photos of things that matter to them  (modules/upload_screen.py)
  2. "mode":      the student chooses to chat by voice or text                      (modules/mode_screen.py)
  3. "interview": the interviewer asks about each photo in turn                     (modules/interview_screen.py)
  4. "summary":   one word per photo, a short summary, and a goodbye                (modules/summary_screen.py)

How Streamlit works: it runs this whole script from top to bottom every time the student does something
(uploads a photo, clicks a button, finishes a recording). Anything we need to remember between runs goes in
st.session_state, a dictionary that survives reruns. st.rerun() starts a new run right away, which we use
after changing what should be on screen.
"""
from dotenv import load_dotenv
from loguru import logger
import streamlit as st

from modules.audio import load_elevenlabs_client, stop_audio
from modules.interview_screen import show_interview_screen
from modules.llm import load_llm_client
from modules.mode_screen import show_mode_screen
from modules.summary_screen import show_summary_screen
from modules.upload_screen import show_upload_screen
from modules.utils import apply_app_styles, load_config

# Must come before anything else is drawn
st.set_page_config(page_title="My Journey", page_icon="🤳", initial_sidebar_state="collapsed")


def start_fresh_session(config):
    """Forget everything from any earlier session, and go to the upload screen.

    Runs when the app first loads, and when the Restart button is pressed. Reloading the page starts a brand-new
    Streamlit session with empty session_state, so nothing is kept then.
    """
    logger.info("Starting a fresh session")
    # Settings kept across Restart:
    # - max_questions_per_photo: the sidebar setting
    # - widget_version: widget keys (uploaders, mic) include it. Raising it gives every widget a new key,
    #   which makes Streamlit draw it fresh and empty. It's kept so keys never repeat.
    max_questions_per_photo = st.session_state.get("max_questions_per_photo", config["MAX_QUESTIONS_PER_IMAGE"])
    widget_version = st.session_state.get("widget_version", 0) + 1
    st.session_state.clear()
    st.session_state["max_questions_per_photo"] = max_questions_per_photo
    st.session_state["widget_version"] = widget_version

    st.session_state["stage"] = "upload"
    st.session_state["chat_mode"] = None  # "voice" or "text", once the student chooses
    st.session_state["uploads"] = [None] * config["MAX_PHOTOS"]  # One per upload slot; None means empty
    st.session_state["photos"] = []  # The uploaded photos, in slot order. Set when the student presses Continue.
    st.session_state["photo_num"] = 0  # Which photo we're discussing, counting from 0
    st.session_state["questions_asked"] = 0  # Follow-up questions asked about the current photo
    st.session_state["messages"] = []  # The conversation with the LLM (see modules/llm.py)
    st.session_state["chat_display"] = []  # What the text chat shows on screen (see modules/interview_screen.py)
    st.session_state["interviewer_instruction"] = None  # See modules/interview_screen.py
    # What's finished so far in the interviewer's current turn, in case the run is interrupted partway.
    # See "Interrupted runs" in modules/interview_screen.py.
    st.session_state["unfinished_turn"] = {"answer": None, "reply": None, "audio": None}


def main():
    load_dotenv()  # Load API keys from the .env file into environment variables
    config = load_config()
    llm_client = load_llm_client()
    elevenlabs_client = load_elevenlabs_client()

    if "stage" not in st.session_state:
        start_fresh_session(config)

    apply_app_styles()
    # Every rerun means the student did something (answered, skipped, restarted), so stop the interviewer's
    # speech from the last run. New speech starts later in this run, after this.
    # A text chat has no speech to stop.
    if st.session_state["chat_mode"] != "text":
        stop_audio()
    with st.sidebar:
        # The key ties this box to st.session_state["max_questions_per_photo"], which start_fresh_session() sets.
        # Changes take effect right away, even mid-interview.
        st.number_input("Follow-up questions per photo", min_value=0, max_value=10, step=1, key="max_questions_per_photo")
        # on_click runs start_fresh_session() as a "callback", before the app reruns and draws anything.
        # That timing matters: Streamlit doesn't allow setting a widget's value (as start_fresh_session() does
        # for the box above) after the widget has been drawn in the same run.
        st.button("Restart", type="primary", on_click=start_fresh_session, args=(config,))

    logger.info(
        f"Stage: {st.session_state['stage']}. Photo {st.session_state['photo_num'] + 1}, "
        f"follow-up questions asked: {st.session_state['questions_asked']} of {st.session_state['max_questions_per_photo']}"
    )

    match st.session_state["stage"]:
        case "upload":
            show_upload_screen(config)
        case "mode":
            show_mode_screen(config)
        case "interview":
            show_interview_screen(config, llm_client, elevenlabs_client)
        case "summary":
            show_summary_screen(config, llm_client, elevenlabs_client)


if __name__ == "__main__":
    main()
