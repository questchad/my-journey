"""The summary screen: a montage of the photos with one word each, an overall summary, a goodbye from the
interviewer, and a button to download the photos and summary as an image.

Editing: the student can change each word and the overall summary. We call each of these a "piece" of text.
  1. A piece is drawn as a button that looks like plain text, with a pencil icon after it.
  2. Clicking it calls start_editing(), and the piece is drawn as a text field with a Done button instead.
  3. Done (or Enter, for a word) calls save_edit(), which stores the new text and redraws the download image.
     Cancel calls cancel_edit(), which closes the field and keeps the old text.
Edits change what's on screen and in the download. They aren't sent to the LLM.

Goodbye: spoken once in a voice chat, or shown as a chat bubble in a text chat.

What this screen keeps in st.session_state:
- "summary": {"photo_words": [one per photo], "overall_summary": text}, including the student's edits
- "summary_png": the download image, always made from the current "summary"
- "editing": the piece being edited: a photo's number (counting from 0), OVERALL_SUMMARY, or None
- "edit_field_<piece>": what's typed in the open text field (Streamlit removes it when the field closes)
- "goodbye": the goodbye's text, its audio until it's played, and whether it's been spoken
"""
import streamlit as st

from modules.audio import play_audio, text_to_speech
from modules.image import make_summary_image
from modules.llm import ask_interviewer, summarize_conversation
from modules.utils import INTERVIEWER_AVATAR, show_title

# The name of the overall summary, as a piece of text to edit. (Each word goes by its photo's number instead.)
OVERALL_SUMMARY = "overall_summary"

# The most characters a student can type
MAX_WORD_LENGTH = 30
MAX_SUMMARY_LENGTH = 600

# CSS (styling) for this screen. Each rule starts with ".st-key-...", which limits it to the container
# with that key, below, so it can't affect other screens.
# ".stButton" matches the text-with-a-pencil buttons, but not Done, which is a different kind of button.
SUMMARY_SCREEN_CSS = """
<style>
/* The words under the photos: the size and weight of a small heading */
.st-key-summary_words .stButton p {
    font-size: 1.75rem;
    font-weight: 600;
    line-height: 1.2;
}
/* The overall summary */
.st-key-summary_paragraph .stButton p {
    font-size: 22px;
}
</style>
"""

# Characters that can have a special meaning in Markdown, like the * in *italics*.
# This table puts a backslash before each one, which tells Markdown to show it as it is.
# (In Python, "\\" means one backslash.)
MARKDOWN_ESCAPES = str.maketrans({character: "\\" + character for character in "\\`*_{}[]()<>#+-.!|~$:/&^=\"'@"})


def show_summary_screen(config, llm_client, elevenlabs_client):
    photos = st.session_state["photos"]
    messages = st.session_state["messages"]

    # Make the summary once (Streamlit reruns this script, and we don't want a new summary each time)
    if "summary" not in st.session_state:
        with st.spinner("Putting together your story..."):
            summary = summarize_conversation(llm_client, config, messages)
            # Make sure there's exactly one word per photo, in case the LLM returned too few or too many
            words = (summary["photo_words"] + [""] * len(photos))[: len(photos)]
            st.session_state["summary"] = {"photo_words": words, "overall_summary": summary["overall_summary"]}
            st.session_state["summary_png"] = make_summary_image(photos, words, summary["overall_summary"])
    summary = st.session_state["summary"]

    st.markdown(SUMMARY_SCREEN_CSS, unsafe_allow_html=True)
    show_title("My Journey", font_size=124)
    # There's no on-screen invitation to edit: the interviewer's goodbye says it (INSTRUCTION_GOODBYE in config.yml).
    # In a text chat, the goodbye is shown here, above the photos, so the student reads it first. Reserve its spot
    # now, and fill it in at the end (say_goodbye(), below), because getting the goodbye is slow and the photos
    # and summary shouldn't wait for it. In a voice chat the spot stays empty and takes up no room.
    goodbye_area = st.container()

    # The montage: each photo with its word underneath
    with st.container(key="summary_words"):
        for photo_num, column in enumerate(st.columns(len(photos))):
            with column:
                # Without this container, a photo narrower than the column sits at the left edge
                with st.container(horizontal_alignment="center"):
                    st.image(photos[photo_num]["image"])
                show_editable_text(photo_num, summary["photo_words"][photo_num])
    st.space("medium")
    with st.container(key="summary_paragraph"):
        show_editable_text(OVERALL_SUMMARY, summary["overall_summary"])
    st.space("medium")

    _, center, _ = st.columns(3)
    center.download_button(
        "Download",
        data=st.session_state["summary_png"],
        file_name="my-journey.png",
        mime="image/png",
        on_click="ignore",  # Downloading doesn't need to rerun the app
        # Off while a text field is open, so the student can't download a version without what they're typing
        disabled=st.session_state.get("editing") is not None,
        width="stretch",
    )

    say_goodbye(config, llm_client, elevenlabs_client, goodbye_area)


def show_editable_text(piece, text):
    """Show one piece of text (a photo's word, or the overall summary) with a pencil, or as a text field if it's being edited."""
    is_word = piece != OVERALL_SUMMARY
    editing = st.session_state.get("editing")  # None until the student first clicks a piece

    if editing != piece:
        # An empty piece still needs something to click. For a photo's words, that's just the pencil, with no words
        # beside it. An empty overall summary says "Add a summary", since a lone pencil mid-page would be easy to miss.
        label = text.translate(MARKDOWN_ESCAPES) or ("" if is_word else "Add a summary")
        st.button(
            label,
            key=f"edit_button_{piece}",
            type="tertiary",  # Looks like plain text: no border or background
            icon=":material/edit:",  # A pencil
            help=None if text else "Add your own words",  # Shown when the mouse rests on a pencil with nothing beside it
            icon_position="right",
            wrap=True,  # Long text continues on a new line. Without this, it's cut off with "..."
            width="stretch",  # As wide as the space it's in, which centers the text
            # Only one piece can be edited at a time. Opening a second would lose what's typed in the first.
            disabled=editing is not None,
            on_click=start_editing,
            args=(piece, text),  # What Streamlit passes to start_editing()
        )
        return

    # A form holds on to what's typed until the student presses Done. Without a form, clicking anywhere
    # outside the field would count as finishing. In a form, Enter also works like pressing Done
    # (for the larger summary field, Enter starts a new line, and Ctrl+Enter or Cmd+Enter finishes).
    with st.form(key=f"edit_form_{piece}", border=False):
        # The key ties the field to st.session_state, where start_editing() has put the current text.
        # The label isn't shown, but screen readers (for blind users) read it aloud.
        field_key = f"edit_field_{piece}"
        if is_word:
            st.text_input(f"Word for photo {piece + 1}", key=field_key, max_chars=MAX_WORD_LENGTH, label_visibility="collapsed")
        else:
            st.text_area("Summary", key=field_key, max_chars=MAX_SUMMARY_LENGTH, label_visibility="collapsed")
        # Done and Cancel side by side, centered. Done comes first, so Enter in the field means Done
        # (Enter presses a form's first button).
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.form_submit_button("Done", type="primary", on_click=save_edit, args=(piece,))
            st.form_submit_button("Cancel", on_click=cancel_edit)


def start_editing(piece, text):
    """Open the text field for one piece, filled with its current text.

    This is a "callback": Streamlit runs it right when the button is clicked, before rerunning the script.
    So the rerun already draws the text field, and we don't need an extra st.rerun().
    """
    st.session_state["editing"] = piece
    st.session_state[f"edit_field_{piece}"] = text


def save_edit(piece):
    """Store what the student typed, and close the text field. Also a callback, run when they press Done."""
    # split() and join() trim the ends, and turn line breaks and repeated spaces into single spaces.
    # The download image does the same to the summary, so this keeps the screen and the download matching.
    new_text = " ".join(st.session_state[f"edit_field_{piece}"].split())
    st.session_state["editing"] = None

    summary = st.session_state["summary"]
    old_text = summary["overall_summary"] if piece == OVERALL_SUMMARY else summary["photo_words"][piece]
    if new_text == old_text:
        return  # Nothing changed, so the download image is still right

    if piece == OVERALL_SUMMARY:
        summary["overall_summary"] = new_text
    else:
        summary["photo_words"][piece] = new_text
    st.session_state["summary_png"] = make_summary_image(
        st.session_state["photos"], summary["photo_words"], summary["overall_summary"]
    )


def cancel_edit():
    """Close the text field without storing what was typed. Also a callback, run when the student presses Cancel."""
    st.session_state["editing"] = None


def say_goodbye(config, llm_client, elevenlabs_client, goodbye_area):
    """The interviewer's goodbye. In a voice chat, speak it once. In a text chat, show it as a chat bubble
    in goodbye_area, the spot show_summary_screen() reserved above the photos.

    The student can click a pencil while the goodbye is still being prepared. Streamlit then stops this run partway
    and starts a new one. So we save each step in the "goodbye" dictionary as soon as it's done, and the new run
    picks up where this one stopped, without asking the LLM twice.

    (Streamlit can stop a run whenever we use st.anything, even st.session_state["x"] = y. Changing a dictionary we
    already took out of session_state is plain Python, so it can't be interrupted between the reply and saving it.)
    """
    if "goodbye" not in st.session_state:
        st.session_state["goodbye"] = {"text": None, "audio": None, "spoken": False}
    goodbye = st.session_state["goodbye"]
    messages = st.session_state["messages"]
    is_voice_chat = st.session_state["chat_mode"] == "voice"

    if goodbye["text"] is None:
        # The goodbye is added to the conversation with what's on screen, so the interviewer can refer to it
        summary = st.session_state["summary"]
        on_screen = (
            "On screen now, the student sees a keyword or short phrase for each photo: "
            + ", ".join(f"Photo {number}: {word}" for number, word in enumerate(summary["photo_words"], start=1))
            + f". And this summary: {summary['overall_summary']}"
        )
        goodbye_instruction = f"{config['INSTRUCTION_GOODBYE']}\n\n{on_screen}"
        # The spinner shows where the goodbye will appear: in its spot above the photos for a text chat, and
        # here at the bottom for a voice chat, where nothing will be shown.
        spinner_area = st.container() if is_voice_chat else goodbye_area
        with spinner_area, st.spinner(text=""):
            goodbye["text"] = ask_interviewer(llm_client, config, messages, goodbye_instruction)
            if is_voice_chat:
                goodbye["audio"] = text_to_speech(elevenlabs_client, goodbye["text"], config)

    if not is_voice_chat:
        # Drawn on every run, because Streamlit removes anything a new run doesn't draw again.
        # "with goodbye_area" puts it in the spot reserved above the photos.
        with goodbye_area, st.chat_message("assistant", avatar=INTERVIEWER_AVATAR):
            st.text(goodbye["text"])  # Not st.markdown, which could turn "$5 of your $20" into a math formula
    elif not goodbye["spoken"]:
        if goodbye["audio"] is None:
            # Only if making the speech failed on an earlier run, after the text was saved
            with st.spinner(text=""):
                goodbye["audio"] = text_to_speech(elevenlabs_client, goodbye["text"], config)
        play_audio(goodbye["audio"])
        goodbye["spoken"] = True  # So it isn't spoken again when the student edits something
        goodbye["audio"] = None  # No longer needed, so free the memory
