"""The interview screen: the interviewer asks about each photo in turn, by voice or text.

For each photo:
  1. The interviewer identifies the photo and asks "Is that right?" (This doesn't count as one of the questions.)
  2. The student answers, and the interviewer asks a follow-up question, up to the number set in the sidebar
     (st.session_state["max_questions_per_photo"], which starts at MAX_QUESTIONS_PER_IMAGE in config.yml).
  3. After the student answers the last follow-up, or presses "Skip to next photo", we move to the next photo.
After the last photo, we go to the summary screen.

The student chose how to chat on the screen before this one. st.session_state["chat_mode"] holds the choice:
- "voice": the interviewer's words are spoken aloud, and the student records answers with the mic.
- "text": both sides are typed, and shown as chat bubbles under the photo. Nothing is spoken or recorded.
Both modes ask the same questions in the same order. Only how words get in and out differs.

Whose turn is it? The interviewer speaks next if either:
- st.session_state["interviewer_instruction"] holds an instruction (at the start of a photo), or
- the student just answered: st.session_state["new_recording"] holds a recording (voice),
  or st.session_state["typed_answer"] holds what they typed (text), or
- an earlier run was interrupted during the interviewer's turn: st.session_state["unfinished_turn"] holds what
  it finished (see below).
Otherwise, the interviewer has spoken and we're waiting for the student.

Two lists hold the conversation:
- st.session_state["messages"] is everything the LLM sees, for all photos (see modules/llm.py).
- st.session_state["chat_display"] is only what the text chat shows, for the current photo. Each item is
  {"role": "assistant" or "user", "text": "..."}. ("assistant" is the interviewer; "user" is the student.)

Interrupted runs: the interviewer's turn has slow steps (transcribing, getting the reply, making the speech). If the
student changes the sidebar setting meanwhile, Streamlit stops the run and starts a new one. The new run should pick
up where the old one stopped, without losing the answer or asking the LLM twice. So the result of each slow step
goes in the dictionary st.session_state["unfinished_turn"] until it's been used:
- "answer": what the student said, until it's added to the conversation (voice only)
- "reply": the interviewer's reply, until it's been spoken, or added to chat_display
- "audio": the reply as speech, until it's played (voice only)
None means that step hasn't been done, or its result has been used. Between turns, all three are None.

Streamlit can stop a run only when we use st.anything, even just reading st.session_state["x"]. It can't stop plain
Python, like changing a dictionary or list we already took out of session_state. So the pattern is:
  1. Before a slow step, take what we need out of session_state.
  2. Save the slow step's result in the dictionary right away, with no st.anything in between.
"""
from loguru import logger
import streamlit as st

from modules.audio import play_audio, text_to_speech, transcribe
from modules.llm import ask_interviewer, photo_message
from modules.utils import INTERVIEWER_AVATAR, show_title

# CSS (styling) for this screen
INTERVIEW_SCREEN_CSS = """
<style>
/* Keep the photo short enough that the mic, or the text chat, fits on screen without scrolling.
   40vh means 40% of the height of the browser window.
   ".st-key-interview_photo" limits this to the photo's container (key="interview_photo" below),
   so it can't clash with the upload screen's photo styling while that screen is being cleared away. */
.st-key-interview_photo img {
    max-height: 40vh;
    width: auto !important;
    max-width: 100%;
    border-radius: 18px;
}
</style>
"""

# The tallest the box that holds the text chat gets, in pixels: room for about three short messages.
# Past that, it scrolls. With the photo at 40% of the window, a taller box would push the typing box, which sits
# right under it, off the bottom of a laptop screen.
TEXT_CHAT_HEIGHT = 260

# CSS for the text chat. (The f before the text lets us fill in TEXT_CHAT_HEIGHT. In an f-string, {{ and }} mean
# a plain { and }.)
TEXT_CHAT_CSS = f"""
<style>
/* Make the chat box only as tall as its messages, up to TEXT_CHAT_HEIGHT, so the typing box sits right under
   the newest message instead of under an empty gap.
   We give the box a fixed height in Python (below), because that's what makes Streamlit keep it scrolled to the
   newest message. This rule then loosens that fixed height into a maximum.
   ".st-key-interview_chat" is the container with key="interview_chat". */
.st-key-interview_chat {{
    height: auto !important;
    max-height: {TEXT_CHAT_HEIGHT}px;
}}
/* Streamlit wraps the box in another element ("stLayoutWrapper") that holds the fixed height a second time, and
   also as a "flex-basis": the size an element claims inside a flexible layout, which wins over height.
   So loosen both. "X:has(> Y)" means "an X directly containing Y".
   (Found by reading Streamlit 1.65's frontend code. Check this after Streamlit upgrades.) */
[data-testid="stLayoutWrapper"]:has(> .st-key-interview_chat) {{
    height: auto !important;
    flex: 0 1 auto !important;
}}
/* Leave room on the right for the scroll bar, which otherwise sits on top of the ends of the lines */
.st-key-interview_chat {{
    padding-right: 20px;
}}
/* The student's messages sit on the right, as in most messaging apps (see show_text_chat() below).
   Those apps show no picture beside your own messages, so hide the student's person icon.
   "stChatMessageAvatarUser" is Streamlit's name for that icon. It isn't an official API, so check this after
   Streamlit upgrades. If it stops matching, the icon just comes back, to the left of the bubble. */
.st-key-interview_chat [data-testid="stChatMessageAvatarUser"] {{
    display: none;
}}
/* Keep a long answer from stretching the whole width, so it still reads as the student's side.
   The limit goes on the wrapper around the student's bubble ("stLayoutWrapper"), not on the bubble itself.
   The wrapper is exactly as wide as the bubble's words, so "85% of the wrapper" on the bubble would mean
   "85% of its own words", and even "My joy" would be squeezed onto two lines.
   On the wrapper, 85% means 85% of the chat's width, and the right-aligned container in show_text_chat()
   keeps the wrapper at the right edge. "X:has(> Y Z)" means "an X directly containing a Y that holds a Z". */
.st-key-interview_chat [data-testid="stLayoutWrapper"]:has(> [data-testid="stChatMessage"] [data-testid="stChatMessageAvatarUser"]) {{
    max-width: 85%;
}}
</style>
"""

# CSS for the button that skips to the next photo: gray, so it doesn't draw the eye.
# ".st-key-skip_button" is the container with key="skip_button", so other buttons aren't affected.
SKIP_BUTTON_CSS = """
<style>
.st-key-skip_button button {
    background-color: #1c2636;  /* A little lighter than the page's dark blue */
    border-color: #3a4558;
    color: #9aa5b5;  /* Gray words */
}
/* A little brighter when the mouse is over it, or it's reached with the keyboard, to show it can be pressed */
.st-key-skip_button button:hover,
.st-key-skip_button button:focus-visible {
    background-color: #263247;
    border-color: #55627a;
    color: #d5dbe5;
}
</style>
"""


def start_interview(chat_mode, config):
    """Go to the interview screen, starting with the first photo. chat_mode is "voice" or "text"."""
    st.session_state["chat_mode"] = chat_mode
    st.session_state["stage"] = "interview"
    start_photo(0, config)


def start_photo(photo_num, config):
    """Move to photo number photo_num (counting from 0), and set up the interviewer to introduce it."""
    photos = st.session_state["photos"]
    st.session_state["photo_num"] = photo_num
    st.session_state["questions_asked"] = 0
    st.session_state["chat_display"] = []  # Each photo starts with a clean text chat
    st.session_state["messages"].append(photo_message(photos[photo_num], photo_num, len(photos)))

    if photo_num == 0:
        if len(photos) == 1:
            image_or_images = "this image that's meaningful to you."
        else:
            image_or_images = "these images that are meaningful to you. Let's talk about the first one."
        instruction = config["INSTRUCTION_WELCOME"].replace("[[IMAGE OR IMAGES]]", image_or_images)
    else:
        instruction = config["INSTRUCTION_NEXT_PHOTO"]
    st.session_state["interviewer_instruction"] = instruction


def go_to_next_photo(config):
    next_photo_num = st.session_state["photo_num"] + 1
    if next_photo_num < len(st.session_state["photos"]):
        start_photo(next_photo_num, config)
    else:
        st.session_state["stage"] = "summary"


def show_interview_screen(config, llm_client, elevenlabs_client):
    photos = st.session_state["photos"]
    photo_num = st.session_state["photo_num"]
    is_text_chat = st.session_state["chat_mode"] == "text"

    # Show the photo first, so it's on screen before the slower steps below
    st.markdown(INTERVIEW_SCREEN_CSS, unsafe_allow_html=True)
    _, middle, _ = st.columns([0.1, 0.8, 0.1])
    with middle:
        show_title(f"Photo {photo_num + 1} of {len(photos)}", font_size=84)
        # Without this container, a photo narrower than the column sits at the left edge
        # The key lets the CSS above target this photo only
        with st.container(horizontal_alignment="center", key="interview_photo"):
            st.image(photos[photo_num]["image"])
        if not is_text_chat:  # The text chat needs the room
            st.space("large")

    # The interviewer's turn, if it's their turn, and then the student's
    if is_text_chat:
        show_text_chat_and_skip(config, llm_client)
    else:
        show_voice_chat(config, llm_client, elevenlabs_client)
        show_skip_button(config)


# A "fragment" is a part of the screen that Streamlit can rerun by itself. When the student sends a message,
# only this function runs again: the title and photo above stay exactly as they are. Without this, every
# message redrew the whole screen, which made it flash and jump to the top.
# Moving to the next photo or the summary still redraws everything: st.rerun() reruns the whole app.
@st.fragment
def show_text_chat_and_skip(config, llm_client):
    show_text_chat(config, llm_client)
    st.space("small")  # Some room below the typing box, so Skip isn't pressed when aiming for the send arrow
    # The skip button is in the fragment too, so that pressing it is handled here, right away
    show_skip_button(config)


def show_skip_button(config):
    """The way to move on early. It's there if needed, but rarely used, so it's kept quiet: gray (SKIP_BUTTON_CSS),
    and at the bottom right, where "next" buttons usually are, and away from the mic in the middle."""
    photos = st.session_state["photos"]
    st.markdown(SKIP_BUTTON_CSS, unsafe_allow_html=True)
    with st.container(horizontal_alignment="right", key="skip_button"):
        # "Skip to next photo" tells the student that what they've said about this photo is kept: we move on,
        # nothing is thrown away. After the last photo there's no next one, and the summary follows.
        is_last_photo = st.session_state["photo_num"] == len(photos) - 1
        skip_clicked = st.button("Finish exercise now" if is_last_photo else "Skip to next photo")
    if skip_clicked:
        # Tell the interviewer what happened. (The API also needs a student message before the next instruction.)
        st.session_state["messages"].append({"role": "user", "content": config["SKIP_MESSAGE"]})
        logger.info(f"Student: {config['SKIP_MESSAGE']}")
        go_to_next_photo(config)
        st.rerun()  # Reruns the whole app, not just the fragment, so the next photo or the summary is drawn


def show_voice_chat(config, llm_client, elevenlabs_client):
    """Voice mode: speak the interviewer's next line, if it's their turn, then show the mic."""
    # The interviewer's turn: at the start of a photo, or after the student records an answer.
    # One spinner covers it all: transcribing the answer, getting the reply, and making the speech.
    # Each step is skipped if an interrupted run already did it (see "Interrupted runs" at the top of this file).
    turn = st.session_state["unfinished_turn"]
    new_recording = st.session_state.get("new_recording")  # Saved by save_recording(), below
    if new_recording or is_interviewers_turn():
        with st.spinner(text=""):
            if new_recording:
                if turn["answer"] is None:
                    turn["answer"] = transcribe_or_discard(elevenlabs_client, new_recording, config)
                # Remove the recording only now that its words are saved. If the run is stopped right here, the next
                # run finds both the recording and the words, and doesn't transcribe again.
                st.session_state.pop("new_recording", None)
                # Clear the saved answer before handle_answer(), which may start a new run and never come back here
                answer = turn["answer"]
                turn["answer"] = None
                handle_answer(answer.strip() or "[The student's recording was silent.]", config)
            reply = get_interviewer_reply(config, llm_client)
            if turn["audio"] is None:
                turn["audio"] = text_to_speech(elevenlabs_client, reply, config)
        # Starts playing, and keeps playing after this run ends, while the student sees the mic below.
        # If the run is stopped here, the audio wasn't sent to the browser, so the next run plays it.
        play_audio(turn["audio"])
        # The turn is finished, so the next run won't speak this line again
        turn["reply"] = None
        turn["audio"] = None

    # The student's turn
    if st.session_state["photo_num"] == 0:
        # By the second photo, the student knows how the mic works
        st.markdown("Click the microphone to start speaking. Click again when you've finished.", text_alignment="center")
    # A new key gives a fresh, empty recorder. save_recording() raises widget_version after each answer.
    mic_key = f"mic_{st.session_state['widget_version']}"
    st.audio_input(
        label="Record your answer",
        label_visibility="hidden",
        sample_rate=config["SAMPLE_RATE"],
        key=mic_key,
        on_change=save_recording,
        args=(mic_key,),  # What Streamlit passes to save_recording()
    )


def transcribe_or_discard(elevenlabs_client, recording, config):
    """Turn the recording into text. If that fails, forget the recording before showing the error.

    Some recordings can never be transcribed (for example, if the service finds one too short). If we kept it, every
    new run would try it again and fail again, and the student would never get the mic back to record another.
    """
    try:
        return transcribe(elevenlabs_client, recording, config)
    except Exception:
        st.session_state.pop("new_recording", None)
        raise  # Carry on with the same error, so it's still shown


def show_text_chat(config, llm_client):
    """Text mode: show this photo's conversation, add the interviewer's next message if it's their turn,
    and show the box the student types in."""
    typed_answer = st.session_state.pop("typed_answer", None)  # Saved by save_typed_answer(), below
    if typed_answer:
        # Save the student's message before the slow step (the reply), so it's shown right away with the others
        st.session_state["chat_display"].append({"role": "user", "text": typed_answer})
        handle_answer(typed_answer, config)

    # Reserve two areas, in the order they appear on screen: the chat, then the typing box right under it.
    # Reserving them first lets us fill them in a different order below.
    st.markdown(TEXT_CHAT_CSS, unsafe_allow_html=True)
    # A container with a fixed height scrolls when its messages don't fit. Streamlit keeps it scrolled to the
    # newest message, as long as it holds chat messages. (TEXT_CHAT_CSS turns the fixed height into a maximum.)
    chat_area = st.container(height=TEXT_CHAT_HEIGHT, border=False, key="interview_chat")
    typing_area = st.container(key="interview_typing")

    # After an answer, keep the typing box on screen while the reply is on its way. (It's grayed out; see
    # submit_mode in show_typing_box().) But when the interviewer speaks first, as at the start of a photo, wait
    # to show it until they have, so the student can't cut them off by answering early.
    interviewer_speaks_first = is_interviewers_turn() and not typed_answer
    if not interviewer_speaks_first:
        with typing_area:
            show_typing_box()

    with chat_area:
        chat_display = st.session_state["chat_display"]
        for message in chat_display:
            if message["role"] == "assistant":
                # The interviewer: on the left, as wide as the chat
                with st.chat_message("assistant", avatar=INTERVIEWER_AVATAR):
                    show_message_text(message["text"])
            else:
                # The student: on the right. width="content" makes the bubble only as wide as its words, and the
                # container around it pushes it to the right edge. (TEXT_CHAT_CSS hides the student's icon.)
                with st.container(horizontal_alignment="right"):
                    with st.chat_message("user", width="content"):
                        show_message_text(message["text"])

        if is_interviewers_turn():
            turn = st.session_state["unfinished_turn"]
            with st.chat_message("assistant", avatar=INTERVIEWER_AVATAR):
                # The reply is typed out as it arrives ("streaming"). st.empty() reserves a spot on the page that
                # we can redraw: each time more of the reply comes in, reply_spot.text() replaces what's there with
                # the reply so far. (st.text, not Markdown: see show_message_text(), below.)
                # If the run is stopped while the reply is being typed out, the unfinished reply isn't kept, and the
                # next run asks the interviewer again. Only the sidebar can do that, and it's for testing.
                reply_spot = st.empty()
                # The spinner shows under the words until the reply is complete. Before the first word, while
                # the model is thinking, it's all there is.
                with st.spinner(text=""):
                    reply = get_interviewer_reply(config, llm_client, on_text=reply_spot.text)
                    # Move the reply from the unfinished turn to the chat. Both lines are plain Python, so the run
                    # can't be stopped between them, which would show the reply twice or not at all.
                    # If the run is stopped after them, the next run draws the reply from the list.
                    # (The loop above has already finished, so this run doesn't draw it twice.)
                    chat_display.append({"role": "assistant", "text": reply})
                    turn["reply"] = None
                # The final reply. Usually it's what was typed out already. It differs if the interviewer declined
                # partway (the fallback reply replaces what was shown), or if an interrupted run had saved the reply.
                reply_spot.text(reply)

    if interviewer_speaks_first:
        with typing_area:
            show_typing_box()


def show_message_text(text):
    """Show the words inside a chat bubble."""
    # st.text shows the words exactly as written. st.markdown would treat some characters as formatting:
    # "I saved $5 of my $20" would turn into a math formula.
    st.text(text)


def show_typing_box():
    """The box the student types in. Call this inside a container: there, Streamlit draws it in place, like any
    other element. Called outside any container, Streamlit would pin it to the bottom of the window instead,
    far from the interviewer's message."""
    # The photo number in the key gives each photo its own box, so a half-typed answer doesn't carry over
    # to the next photo
    box_key = f"typing_box_{st.session_state['widget_version']}_{st.session_state['photo_num']}"
    st.chat_input(
        "Type your answer",
        key=box_key,
        submit_mode="disable",  # After the student sends a message, no more typing until the interviewer has replied
        on_submit=save_typed_answer,
        args=(box_key,),  # What Streamlit passes to save_typed_answer()
    )


def save_recording(mic_key):
    """Save the student's recording as soon as they finish it.

    This is a "callback": Streamlit runs it right when the recording changes, before rerunning the script.
    Saving the recording here, rather than handling it where the mic is drawn, lets the next run transcribe it,
    get the interviewer's reply, and make the speech, all in one run under one spinner.
    """
    st.session_state["new_recording"] = st.session_state[mic_key]
    st.session_state["widget_version"] += 1  # The next mic gets a new key, so it starts empty


def save_typed_answer(box_key):
    """Save the student's typed answer as soon as they send it. A callback, like save_recording() above.

    There's no need to raise widget_version here: Streamlit empties the typing box by itself.
    """
    st.session_state["typed_answer"] = st.session_state[box_key]


def handle_answer(answer, config):
    """Add the student's answer (text, in both modes) to the conversation, and set up what the interviewer does next."""
    st.session_state["messages"].append({"role": "user", "content": answer})
    # Logged here, where voice and text chats meet, so the log shows both sides of the conversation in either mode
    logger.info(f"Student: {answer}")

    if st.session_state["questions_asked"] < st.session_state["max_questions_per_photo"]:  # Set in the sidebar
        st.session_state["questions_asked"] += 1
        st.session_state["interviewer_instruction"] = config["INSTRUCTION_CHAT"]
    else:
        # Done with this photo. The next photo, or the summary, needs a fresh screen, so start a new run.
        go_to_next_photo(config)
        st.rerun()


def is_interviewers_turn():
    """True if an instruction is waiting for the interviewer, or an interrupted run left a reply to speak or show."""
    return bool(st.session_state["interviewer_instruction"]) or st.session_state["unfinished_turn"]["reply"] is not None


def get_interviewer_reply(config, llm_client, on_text=None):
    """Send the waiting instruction to the interviewer and return the reply text.

    If an interrupted run already got the reply, return that one instead of asking again.
    The reply stays in "unfinished_turn" until the caller has spoken it or added it to the chat, and clears it.

    on_text is optional: a function called with the reply so far as it arrives, used by the text chat to show
    the reply being typed out (see ask_interviewer() in modules/llm.py).
    """
    # Take everything out of session_state before the slow step (see "Interrupted runs" at the top of this file)
    turn = st.session_state["unfinished_turn"]
    messages = st.session_state["messages"]
    instruction = st.session_state["interviewer_instruction"]

    if turn["reply"] is None:
        turn["reply"] = ask_interviewer(llm_client, config, messages, instruction, on_text=on_text)
    # If the run is stopped right here, the next run finds the saved reply, and only clears the instruction
    st.session_state["interviewer_instruction"] = None
    return turn["reply"]
