"""An automated test of the whole app: upload -> mode -> interview -> summary, by voice and by text.

How to run it, from any folder (it takes a few seconds, needs no API keys, and makes no network calls):

    .venv/bin/python tests/flow_test.py             Run every scenario
    .venv/bin/python tests/flow_test.py restart     Run only scenarios with "restart" in their name
    .venv/bin/python tests/flow_test.py --verbose   Also show the app's own log messages

It prints one PASS or FAIL line per scenario. The exit code (a number a program leaves behind when it ends,
which other tools can read) is 0 if everything passed, and 1 if anything failed.

How it works:
- AppTest is Streamlit's own testing tool. It runs app.py without a browser, and gives us a list of what the app
  drew (buttons, text, and so on). We can "click" a button or "type" in a box, then call run(), which does what
  Streamlit does when a real student clicks: runs the app's script again.
- The app talks to two paid services: Anthropic (the interviewer's words) and ElevenLabs (speech). Here we swap
  both for "fakes" (also called "mocks"): small stand-ins that answer instantly with made-up replies, and write
  down every request they get, so we can check what the app asked for.

What it can't check: anything only a browser does. That includes how the screens look, the CSS, whether sound
really plays or stops, the microphone itself, scrolling, and the downloaded file. It also can't tell whether the
real services would accept our requests, or whether their replies are any good.
"""
import base64
import inspect
import io
import json
import logging
import os
from pathlib import Path
import socket
import sys
import traceback
from types import SimpleNamespace
from unittest import mock

# The app opens "config.yml" and "assets/qb-avatar.svg" by relative path, and imports from modules/. So work from the
# project's main folder (one up from tests/), and tell Python to look for imports there too.
# This has to come before the imports from modules/, below.
PROJECT_FOLDER = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_FOLDER)
sys.path.insert(0, str(PROJECT_FOLDER))

# If this is set on someone's computer, debug mode could make the app write image files. Ignore it here.
os.environ.pop("YOUR_STORY_DEBUG_MODE", None)

from anthropic.resources.messages import Messages as RealMessages
from elevenlabs.speech_to_text.client import SpeechToTextClient as RealSpeechToText
from elevenlabs.text_to_speech.client import TextToSpeechClient as RealTextToSpeech
from loguru import logger
from PIL import Image
import streamlit as st
from streamlit.proto.WidgetStates_pb2 import WidgetStates
from streamlit.runtime.scriptrunner import RerunData, get_script_run_ctx
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import FileUploader
import yaml

from modules import audio, interview_screen

# Streamlit warns when it's used outside a running app, as we do to clear its cache. That's expected here.
logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context").disabled = True

with open("config.yml") as config_file:
    CONFIG = yaml.safe_load(config_file)

# What the fake interviewer says when it's asked for a summary, unless a scenario changes it
DEFAULT_WORDS = ["Courage", "Robots", "Home"]
DEFAULT_SUMMARY = "You kept going when things got hard. You found your people along the way."

# One color per photo, so we can tell the photos apart
PHOTO_COLORS = ["red", "green", "blue"]


# ---------------------------------------------------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------------------------------------------------


class CheckFailed(Exception):
    """Raised when something isn't as it should be. It ends the scenario, and its message is printed."""


def check(is_ok, message):
    if not is_ok:
        raise CheckFailed(message)


def check_equal(actual, expected, what):
    check(actual == expected, f"{what}: expected {expected!r}, but got {actual!r}")


# ---------------------------------------------------------------------------------------------------------------------
# The fakes
# ---------------------------------------------------------------------------------------------------------------------


def check_arguments(real_function, arguments):
    """Raise a TypeError if the real function wouldn't accept arguments with these names.

    A fake accepts anything, so it would hide a misspelled argument. This compares the app's call with the real
    function's "signature" (its list of argument names), without running the real function.
    """
    # The first None stands in for "self", the object a method belongs to
    inspect.signature(real_function).bind(None, **arguments)


def happen(events, step):
    """If a scenario planned something for this step, do it now, once.

    events is a dictionary of functions to call, like {"reply": function}. The steps are "transcribe", "reply",
    "speech" and "play". See Student.change_during(), below.
    """
    event = events.pop(step, None)
    if event:
        event()


class FakeLLM:
    """Stands in for anthropic.Anthropic(). The app calls fake_llm.messages.create(...)."""

    def __init__(self, events):
        self.events = events  # See happen(), above
        self.messages = self  # So that fake_llm.messages.create(...) finds create(), below
        self.requests = []  # Everything the app sent, one dictionary per request
        self.streamed_requests = 0  # How many of those asked for the reply in pieces
        self.replies = []  # The interviewer's replies (not the summaries)
        self.next_replies = []  # A scenario can put specific replies here, to be used first
        self.decline_next = False  # Set to True to act as if safety checks declined the next request
        self.words = DEFAULT_WORDS
        self.overall_summary = DEFAULT_SUMMARY

    def create(self, **request):
        """The whole reply at once. Voice chats, the summary and the goodbye use this."""
        check_arguments(RealMessages.create, request)
        response = self.answer(request)
        if response.is_interviewer_line:
            happen(self.events, "reply")
        return response

    def stream(self, **request):
        """The reply in pieces, as the text chat asks for it. Returns a FakeStream, below."""
        check_arguments(RealMessages.stream, request)
        self.streamed_requests += 1
        return FakeStream(self.answer(request), self.events)

    def answer(self, request):
        """Write down the request, and make up the response to it."""
        # list(...) makes a copy, because the app keeps adding to its own list after this request
        self.requests.append({**request, "messages": list(request["messages"])})

        if self.decline_next:
            self.decline_next = False
            return self.response([], stop_reason="refusal")

        is_summary = "format" in request["output_config"]  # The app wants the summary, as JSON
        if is_summary:
            text = json.dumps({"photo_words": self.words, "overall_summary": self.overall_summary})
        else:
            text = self.next_replies.pop(0) if self.next_replies else f"Interviewer line {len(self.replies) + 1}."
            self.replies.append(text)
        # The real model sends a hidden "thinking" block before its text. The app should never show it.
        thinking = SimpleNamespace(type="thinking", thinking="SECRET THOUGHTS")
        response = self.response([thinking, SimpleNamespace(type="text", text=text)])
        response.is_interviewer_line = not is_summary
        return response

    def response(self, blocks, stop_reason="end_turn"):
        # SimpleNamespace is a plain object with whatever fields we give it: response.content, and so on
        usage = SimpleNamespace(input_tokens=1, cache_read_input_tokens=0, output_tokens=1)
        return SimpleNamespace(content=blocks, stop_reason=stop_reason, usage=usage, is_interviewer_line=False)

    def summary_requests(self):
        return [request for request in self.requests if "format" in request["output_config"]]


class FakeStream:
    """Stands in for what llm_client.messages.stream(...) gives: a reply that arrives a piece at a time.

    The app uses it as "with ... as stream:", reads stream.text_stream, then calls stream.get_final_message().
    """

    def __init__(self, response, events):
        self.response = response
        self.events = events  # See happen(), above
        self.pieces_sent = 0

    def __enter__(self):  # Python calls this at the start of "with"
        return self

    def __exit__(self, *problem):  # And this at the end, even if the app was stopped partway
        return False  # False means: if there was an error, let it carry on

    @property
    def text_stream(self):
        """The reply's words, one at a time. Hidden thinking isn't included, as with the real thing."""
        text = "".join(block.text for block in self.response.content if block.type == "text")
        for word in text.split(" "):
            yield word if self.pieces_sent == 0 else " " + word
            self.pieces_sent += 1
            if self.pieces_sent == 1:
                happen(self.events, "streaming")  # After the first word is on screen, with more to come

    def get_final_message(self):
        if self.response.is_interviewer_line:
            happen(self.events, "reply")  # The whole reply has arrived
        return self.response


class FakeElevenLabs:
    """Stands in for ElevenLabs(...).

    The app calls fake.speech_to_text.convert(...) and fake.text_to_speech.convert(...).
    A fake "recording" is just the student's words as bytes, so transcribing it means reading them back.
    Fake "speech" is the interviewer's words as bytes, so we can tell which line is being played.
    """

    def __init__(self, events):
        self.events = events  # See happen(), above
        self.speech_to_text =SimpleNamespace(convert=self.transcribe)
        self.text_to_speech = SimpleNamespace(convert=self.speak)
        self.transcribed = []  # What the student said, one item per request
        self.spoken = []  # What the interviewer said, one item per request

    def transcribe(self, **request):
        check_arguments(RealSpeechToText.convert, request)
        words = request["file"].read().decode("utf-8")
        self.transcribed.append(words)
        happen(self.events, "transcribe")
        return SimpleNamespace(text=words)

    def speak(self, **request):
        check_arguments(RealTextToSpeech.convert, request)
        self.spoken.append(request["text"])
        happen(self.events, "speech")
        speech = request["text"].encode("utf-8")
        # The real service sends speech in pieces, so do the same
        return iter([speech[:5], speech[5:]])


# ---------------------------------------------------------------------------------------------------------------------
# A student using the app
# ---------------------------------------------------------------------------------------------------------------------


class Student:
    """One student's visit to the app, with fresh fakes. Its methods do what a student would do on screen."""

    def __init__(self):
        self.events = {}  # What should happen during the app's slow steps. See change_during(), below.
        self.llm = FakeLLM(self.events)
        self.speech = FakeElevenLabs(self.events)
        self.played = []  # The interviewer's lines that were sent to the browser to play (not the goodbye)
        # The app builds each client once and keeps it (st.cache_resource). Forget the last scenario's fakes,
        # so the app builds new ones, and gets the ones we just made.
        st.cache_resource.clear()
        mock.patch("anthropic.Anthropic", return_value=self.llm).start()
        mock.patch("modules.audio.ElevenLabs", return_value=self.speech).start()
        mock.patch("modules.interview_screen.play_audio", side_effect=self.play_audio).start()

        self.app = AppTest.from_file(str(PROJECT_FOLDER / "app.py"), default_timeout=30)
        self.run()

    # --- Looking at the screen ---

    def __getitem__(self, name):
        """A shortcut: student["stage"] means st.session_state["stage"]."""
        return self.app.session_state[name]

    def page_text(self):
        """All the st.markdown() text on screen, as one string."""
        return "\n".join(element.value for element in self.app.markdown)

    def button(self, label):
        matches = [button for button in self.app.button if button.label == label]
        labels = [button.label for button in self.app.button]
        check_equal(len(matches), 1, f"Number of {label!r} buttons (the buttons on screen are {labels})")
        return matches[0]

    def skip_button(self):
        """The button that moves on from the current photo. Its words depend on whether this is the last photo."""
        is_last_photo = self["photo_num"] == len(self["photos"]) - 1
        return self.button("Finish exercise now" if is_last_photo else "Skip to next photo")

    def pencil(self, piece):
        """The button that opens a piece of the summary for editing: a photo's number from 0, or "overall_summary"."""
        return self.app.button(key=f"edit_button_{piece}")

    def bubbles(self):
        """The chat bubbles on screen, as (who, text) pairs. Text drawn as Markdown is labeled, because it shouldn't be."""
        return [
            (
                bubble.name,
                "".join([text.value for text in bubble.text] + [f"[Markdown] {text.value}" for text in bubble.markdown]),
            )
            for bubble in self.app.chat_message
        ]

    def speech_on_page(self):
        """The words in each hidden audio player on the page."""
        marker = "data:audio/mp3;base64,"
        return [
            # base64 is a way of writing bytes as plain text. This turns it back into words.
            base64.b64decode(element.value.split(marker)[1].split('"')[0]).decode("utf-8")
            for element in self.app.markdown
            if marker in element.value
        ]

    def stops_audio(self):
        """True if this run put the script that stops earlier speech on the page."""
        return any("audio.pause()" in element.proto.body for element in self.app.get("html"))

    def play_audio(self, audio_bytes):
        """Runs in place of the app's play_audio() on the interview screen: calls the real one, and notes the line."""
        happen(self.events, "play")
        audio.play_audio(audio_bytes)
        # If Streamlit stops the run inside play_audio(), before the audio is sent, we never get to this line
        self.played.append(audio_bytes.decode("utf-8"))

    # --- Doing things ---

    def change_during(self, step, widget, value):
        """Plan for the student to change a widget (the sidebar's number box, or Restart) during a slow step.

        Nothing about the interruption is faked. During the step, we send Streamlit the same request a browser
        sends when a widget changes. Streamlit itself then stops the run, wherever it really would (the next time
        the app uses st.anything), and starts a new one. So one call to run() covers both runs.
        """
        # Set the new value just long enough to copy what the browser would send, then put the old one back.
        # Otherwise, AppTest would send the change at the start of the run instead.
        old_value = widget.value
        widget.set_value(value)
        change = RerunData(widget_states=WidgetStates(widgets=[widget._widget_state]))
        widget.set_value(old_value)
        # get_script_run_ctx() gives access to the run in progress
        self.events[step] = lambda: get_script_run_ctx().script_requests.request_rerun(change)

    def change_questions_during(self, step, count):
        self.change_during(step, self.app.sidebar.number_input(key="max_questions_per_photo"), count)

    def run(self):
        """Run the app's script again, then check what should be true on every screen."""
        self.app.run()
        errors = [f"{error.message}\n{''.join(error.stack_trace)}" for error in self.app.exception]
        check(not errors, "The app crashed: " + "\n".join(errors))
        check_message_order(self["messages"], "the saved conversation")
        for request in self.llm.requests:
            check_message_order(request["messages"], "a request to the LLM")
        check("SECRET THOUGHTS" not in self.page_text() + str(self.bubbles()), "The LLM's hidden thinking was shown")

    def click(self, button):
        button.click()  # AppTest raises an error if the button is disabled, as a real one couldn't be clicked
        self.run()

    def set_questions_per_photo(self, count):
        self.app.sidebar.number_input(key="max_questions_per_photo").set_value(count)
        self.run()

    def upload(self, slot, file_bytes=None):
        """Upload a photo in one of the slots, counting from 0. The app's own process_image() handles it.

        What's bypassed: the browser's file picker. AppTest hands the file straight to the uploader.
        """
        file_bytes = file_bytes or make_photo_file(PHOTO_COLORS[slot])
        uploader = self.app.file_uploader(key=f"uploader_{slot}_{self['widget_version']}")
        uploader.upload(f"photo{slot}.png", file_bytes, "image/png")
        self.run()

    def start(self, mode, photo_count, questions):
        """Go from the upload screen to the start of the interview."""
        self.set_questions_per_photo(questions)
        for slot in range(photo_count):
            self.upload(slot)
        self.click(self.button("Continue"))
        check_equal(self["stage"], "mode", "Stage after Continue")
        self.click(self.button("Voice chat" if mode == "voice" else "Text chat"))
        check_equal(self["stage"], "interview", "Stage after choosing how to chat")
        check_equal(self["chat_mode"], mode, "Chat mode")

    def record(self, words):
        """Answer by voice.

        What's bypassed: the microphone and the recorder in the browser, so no real sound is involved.
        AppTest can see st.audio_input but can't use it. Behind the scenes, though, Streamlit sends a recording to
        the app the same way as an uploaded file. So we take the mic's place on the page with one of AppTest's
        file uploaders that carries the mic's id. From there on it's the real thing: Streamlit sees that the mic's
        value changed, and calls the app's save_recording() callback itself.
        This leans on AppTest's inner workings, so a Streamlit upgrade could break it.
        """
        mic = self.mic()
        stand_in = FileUploader(mic.proto, mic.root)
        stand_in.upload("recording.wav", words.encode("utf-8"), "audio/wav")
        # Every element sits in some container's "children". Find the mic there, and swap it.
        for node in list(self.app.main):
            children = getattr(node, "children", {})
            for position, child in children.items():
                if child is mic:
                    children[position] = stand_in
        self.run()

    def mic(self):
        mics = self.app.get("audio_input")
        check_equal(len(mics), 1, "Number of mics on screen")
        return mics[0]

    def type(self, words):
        """Answer by text."""
        check_equal(len(self.app.chat_input), 1, "Number of typing boxes on screen")
        self.app.chat_input[0].set_value(words)
        self.run()

    def answer(self, words):
        if self["chat_mode"] == "voice":
            self.record(words)
        else:
            self.type(words)


def make_photo_file(color):
    """A small PNG photo, as the bytes of a file. Each color gives a different photo."""
    file = io.BytesIO()  # A "virtual file" in memory
    Image.new("RGB", (300, 200), color).save(file, format="PNG")
    return file.getvalue()


def photo_color(photo):
    """The color of a photo the app has stored, as (red, green, blue)."""
    return photo["image"].convert("RGB").getpixel((0, 0))


def check_message_order(messages, where):
    """The API's rule: every "system" message (an instruction) comes right after a "user" message."""
    roles = [message["role"] for message in messages]
    for position, role in enumerate(roles):
        if role == "system":
            check(position > 0 and roles[position - 1] == "user", f"In {where}, a system message is misplaced: {roles}")


def instructions(messages):
    """The names of the instructions the interviewer got, in order, like ["WELCOME", "CHAT", "GOODBYE"]."""
    # Compare only the start of each, because the app fills in or adds to some of them
    names = ["WELCOME", "CHAT", "NEXT_PHOTO", "SUMMARY", "GOODBYE"]
    found = []
    for message in messages:
        if message["role"] == "system":
            found.append(next(name for name in names if message["content"][:40] == CONFIG[f"INSTRUCTION_{name}"][:40]))
    return found


# ---------------------------------------------------------------------------------------------------------------------
# The scenarios. Each function whose name starts with "scenario_" is one, and its first line of text is its title.
# ---------------------------------------------------------------------------------------------------------------------


def do_whole_interview(student, photo_count, questions):
    """Answer every question about every photo, checking each step. Works for voice and text."""
    is_voice = student["chat_mode"] == "voice"
    answers = []

    for photo_num in range(photo_count):
        check_equal(student["photo_num"], photo_num, "Photo number")
        check(f"Photo {photo_num + 1} of {photo_count}" in student.page_text(), f"No title for photo {photo_num + 1}")
        student.skip_button()  # Fails if it's missing, or has the wrong words for this photo

        # The interviewer has introduced the photo. That doesn't count as a question.
        check_equal(student["questions_asked"], 0, "Questions asked at the start of a photo")
        expected_bubbles = [("assistant", student.llm.replies[-1])]  # A text chat starts empty for each photo

        # One answer to "Is that right?", then one to each follow-up question
        for question_num in range(questions + 1):
            # Before the student answers: is the interviewer's latest line on screen (or being spoken)?
            check_equal(student["stage"], "interview", f"Stage at photo {photo_num + 1}, question {question_num}")
            check_equal(student["questions_asked"], question_num, "Questions asked")
            if is_voice:
                check_equal(student.speech_on_page(), [student.llm.replies[-1]], "Speech playing")
                check_equal(student.bubbles(), [], "Chat bubbles in a voice chat")
                check_equal(len(student.app.chat_input), 0, "Typing boxes in a voice chat")
                mic_id = student.mic().proto.id
            else:
                check_equal(student.bubbles(), expected_bubbles, "Chat bubbles on screen")
                saved_bubbles = [(message["role"], message["text"]) for message in student["chat_display"]]
                check_equal(saved_bubbles, expected_bubbles, "chat_display")
                check_equal(len(student.app.get("audio_input")), 0, "Mics in a text chat")

            # Dollar signs, because Markdown would turn them into a math formula
            answer = f"Photo {photo_num + 1}, answer {question_num}: I saved $5 of my $20"
            replies_before = len(student.llm.replies)
            student.answer(answer)
            answers.append(answer)

            check(
                any(message == {"role": "user", "content": answer} for message in student["messages"]),
                f"The answer {answer!r} isn't in the conversation",
            )
            check_equal(len(student.llm.replies), replies_before + 1, "The interviewer speaks once per answer. Lines")
            expected_bubbles += [("user", answer), ("assistant", student.llm.replies[-1])]
            if is_voice and student["stage"] == "interview":
                check(student.mic().proto.id != mic_id, "The mic wasn't replaced with an empty one after an answer")

    check_equal(student["stage"], "summary", "Stage after the last answer")
    expected = ["WELCOME"] + ["CHAT"] * questions
    expected += (["NEXT_PHOTO"] + ["CHAT"] * questions) * (photo_count - 1)
    expected += ["GOODBYE"]
    check_equal(instructions(student["messages"]), expected, "The interviewer's instructions, in order")
    return answers


def check_summary_screen(student, photo_count):
    check_equal(len(student.llm.summary_requests()), 1, "Number of summary requests")
    check_equal(student["summary"]["photo_words"], DEFAULT_WORDS[:photo_count], "Words on the summary")
    check_equal(student["summary"]["overall_summary"], DEFAULT_SUMMARY, "Overall summary")
    check_equal(len(student.app.image), photo_count, "Photos on the summary screen")
    check_is_png(student["summary_png"])
    check(not student.app.download_button[0].disabled, "Download is disabled")


def check_is_png(file_bytes):
    image = Image.open(io.BytesIO(file_bytes))
    image.load()  # Reads the whole image, so a broken file raises an error here
    check_equal(image.format, "PNG", "Format of the download image")


def scenario_voice_full():
    """Voice chat, 3 photos, every question"""
    student = Student()
    check_equal(student["stage"], "upload", "First stage")
    questions = CONFIG["MAX_QUESTIONS_PER_IMAGE"]  # The setting's starting value
    check_equal(student["max_questions_per_photo"], questions, "Starting questions per photo")
    student.start("voice", photo_count=3, questions=questions)

    answers = do_whole_interview(student, photo_count=3, questions=questions)
    check_equal(student.speech.transcribed, answers, "Recordings transcribed")
    check_equal(student.speech.spoken, student.llm.replies, "Lines turned into speech")
    check_equal(student.llm.streamed_requests, 0, "Replies asked for in pieces, in a voice chat (speech needs it whole)")
    check_summary_screen(student, photo_count=3)

    # The goodbye is spoken once, when the summary appears...
    goodbye = student.llm.replies[-1]
    check_equal(student.speech_on_page(), [goodbye], "Speech playing on the summary screen")
    check(student.stops_audio(), "Earlier speech isn't stopped at the start of a run")
    # ...and not again after a rerun
    requests_before = len(student.llm.requests)
    student.run()
    check_equal(student.speech_on_page(), [], "Speech playing after a rerun")
    check_equal(student.speech.spoken.count(goodbye), 1, "Times the goodbye was made into speech")
    check_equal(len(student.llm.requests), requests_before, "LLM requests after a rerun")


def scenario_text_full():
    """Text chat, 2 photos, every question, no speech"""
    student = Student()
    student.start("text", photo_count=2, questions=2)
    do_whole_interview(student, photo_count=2, questions=2)
    check_summary_screen(student, photo_count=2)

    # The goodbye is a chat bubble. It's drawn again on every run, but asked for only once.
    goodbye = [("assistant", student.llm.replies[-1])]
    check_equal(student.bubbles(), goodbye, "Goodbye bubble")
    requests_before = len(student.llm.requests)
    student.run()
    check_equal(student.bubbles(), goodbye, "Goodbye bubble after a rerun")
    check_equal(len(student.llm.requests), requests_before, "LLM requests after a rerun")

    # Each interviewer line in the chat is typed out as it arrives ("streamed"): the welcome, 2 follow-ups, then
    # for the second photo its introduction and 2 follow-ups. The summary and the goodbye come all at once.
    check_equal(student.llm.streamed_requests, 6, "Replies typed out as they arrive, in a text chat")

    # The app still builds the ElevenLabs client when it starts, but a text chat must never use it
    check_equal(student.speech.spoken, [], "Lines turned into speech in a text chat")
    check_equal(student.speech.transcribed, [], "Recordings transcribed in a text chat")
    check_equal(student.speech_on_page(), [], "Audio players in a text chat")
    check(not student.stops_audio(), "The script that stops speech is on the page in a text chat")


def skip_through(mode):
    """Skip photo 1 without answering, answer once about photo 2, then skip that one too, which ends the interview."""
    student = Student()
    student.start(mode, photo_count=2, questions=3)

    student.click(student.skip_button())
    check_equal(student["stage"], "interview", "Stage after a skip")
    check_equal(student["photo_num"], 1, "Photo number after a skip")
    check("Photo 2 of 2" in student.page_text(), "The second photo's title isn't on screen after a skip")
    skip_message = {"role": "user", "content": CONFIG["SKIP_MESSAGE"]}
    check_equal(student["messages"].count(skip_message), 1, "Skip messages after one skip")

    student.answer("Yes, that's right")
    check_equal(student["questions_asked"], 1, "Questions asked about photo 2")
    if mode == "text":
        check_equal(len(student.bubbles()), 3, "Bubbles for photo 2 (photo 1's should be gone)")

    student.click(student.skip_button())
    check_equal(student["stage"], "summary", "Stage after skipping the last photo")
    check_equal(student["messages"].count(skip_message), 2, "Skip messages after skipping the last photo")
    check_equal(
        instructions(student["messages"]), ["WELCOME", "NEXT_PHOTO", "CHAT", "GOODBYE"], "Instructions after skipping"
    )
    check_summary_screen(student, photo_count=2)
    expected_speech = student.llm.replies if mode == "voice" else []
    check_equal(student.speech.spoken, expected_speech, "Lines turned into speech")


def scenario_voice_skip():
    """Voice chat: "Skip to next photo", and "Finish exercise now" on the last photo"""
    skip_through("voice")


def scenario_text_skip():
    """Text chat: "Skip to next photo", and "Finish exercise now" on the last photo"""
    skip_through("text")


def scenario_edit_summary():
    """Editing the summary: Done, Cancel, an empty word, and what's disabled meanwhile"""
    student = Student()
    student.llm.words = ["C# & *me*"]  # Only one word for two photos, and with characters Markdown treats as special
    student.start("voice", photo_count=2, questions=0)
    student.click(student.skip_button())
    student.click(student.skip_button())
    check_equal(student["summary"]["photo_words"], ["C# & *me*", ""], "Words, when the LLM returns too few")
    check_equal(student.pencil(0).label, r"C\# \& \*me\*", "Markdown characters get a backslash")
    check_equal(student.pencil(1).label, "", "Label for an empty word (just the pencil)")
    check("Now it's your turn" not in student.page_text(), "The invitation to edit is on screen (the goodbye says it now)")
    pieces = [0, 1, "overall_summary"]
    requests_before, spoken_before = len(student.llm.requests), len(student.speech.spoken)

    def open_field(piece, field_type, expected_text):
        """Click a piece, check the screen while it's open, and return its text field."""
        student.click(student.pencil(piece))
        field = getattr(student.app, field_type)(key=f"edit_field_{piece}")
        check_equal(field.value, expected_text, f"Text in the open field for {piece!r}")
        buttons_on_screen = {button.key for button in student.app.button}
        check(f"edit_button_{piece}" not in buttons_on_screen, "The open piece still has its pencil")
        for other in pieces:
            if other != piece:
                check(student.pencil(other).disabled, f"Pencil {other!r} isn't disabled while {piece!r} is open")
        check(student.app.download_button[0].disabled, "Download isn't disabled while a field is open")
        return field

    def check_all_closed():
        check_equal(student["editing"], None, "Piece being edited")
        check(not any(student.pencil(piece).disabled for piece in pieces), "A pencil is disabled with no field open")
        check(not student.app.download_button[0].disabled, "Download is disabled with no field open")

    # Change a word. Extra spaces should be tidied up.
    png = student["summary_png"]
    open_field(0, "text_input", "C# & *me*").set_value("  Big   dreams ")
    student.click(student.button("Done"))
    check_all_closed()
    check_equal(student["summary"]["photo_words"], ["Big dreams", ""], "Words after an edit")
    check_equal(student.pencil(0).label, "Big dreams", "Word on screen after an edit")
    check(student["summary_png"] != png, "The download image didn't change after editing a word")
    check_is_png(student["summary_png"])

    # Cancel keeps the old text, and what was typed doesn't come back the next time the field opens
    png = student["summary_png"]
    open_field(0, "text_input", "Big dreams").set_value("Never mind")
    student.click(student.button("Cancel"))
    check_all_closed()
    check_equal(student["summary"]["photo_words"], ["Big dreams", ""], "Words after Cancel")
    check(student["summary_png"] == png, "The download image changed after Cancel")
    open_field(0, "text_input", "Big dreams")
    student.click(student.button("Done"))  # Done with no changes
    check_all_closed()
    check(student["summary_png"] == png, "The download image changed, though the text didn't")

    # Fill in the empty word, with something long
    open_field(1, "text_input", "").set_value("Perseverance and stubbornness!")
    student.click(student.button("Done"))
    check_equal(student["summary"]["photo_words"], ["Big dreams", "Perseverance and stubbornness!"], "Both words")
    check(student["summary_png"] != png, "The download image didn't change after filling in a word")

    # Change the overall summary, with a line break in it
    png = student["summary_png"]
    open_field("overall_summary", "text_area", DEFAULT_SUMMARY).set_value("I did it.\nMy way.")
    student.click(student.button("Done"))
    check_all_closed()
    check_equal(student["summary"]["overall_summary"], "I did it. My way.", "Overall summary after an edit")
    check(student["summary_png"] != png, "The download image didn't change after editing the summary")

    # Clear the overall summary altogether
    open_field("overall_summary", "text_area", "I did it. My way.").set_value("")
    student.click(student.button("Done"))
    check_equal(student.pencil("overall_summary").label, "Add a summary", "Label for an empty summary")
    check_is_png(student["summary_png"])

    # Spanish letters and punctuation, which the bundled font (Poppins) can draw
    png = student["summary_png"]
    open_field(0, "text_input", "Big dreams").set_value("¡Sueños, mamá!")
    student.click(student.button("Done"))
    check_equal(student["summary"]["photo_words"][0], "¡Sueños, mamá!", "Word in Spanish")
    check(student["summary_png"] != png, "The download image didn't change after a word in Spanish")
    check_is_png(student["summary_png"])
    # A font draws the same "missing character" box for anything it can't draw. None of these should be that box.
    from modules.image import SUMMARY_IMAGE_FONT, SUMMARY_IMAGE_WORD_FONT, wrap_text
    from PIL import ImageFont

    # Both font files: regular for the summary, semi-bold for the words
    for font_file in [SUMMARY_IMAGE_WORD_FONT, SUMMARY_IMAGE_FONT]:
        font = ImageFont.truetype(font_file, size=32)
        missing_box = bytes(font.getmask("\uffff"))  # A character no font has
        for character in "ñÑáéíóúüÁÉÍÓÚÜ¿¡":
            check(bytes(font.getmask(character)) != missing_box, f"{font_file} can't draw {character!r}")

    # A very long summary with one very long "word" still fits between the image's edges
    long_text = "Wide words matter: " + "W" * 120 + " " + "and then many more ordinary words follow along. " * 9
    lines = wrap_text(long_text, font, max_width=780)
    check(all(font.getlength(line) <= 780 for line in lines), "A wrapped line is wider than its space")
    check_equal("".join(lines).replace(" ", ""), long_text.replace(" ", ""), "Wrapped text, ignoring spaces")

    # All those reruns shouldn't have asked the LLM for anything, or spoken the goodbye again
    check_equal(len(student.llm.requests), requests_before, "LLM requests after editing")
    check_equal(len(student.speech.spoken), spoken_before, "Lines spoken after editing")


def scenario_restart():
    """Restart mid-interview, then a second session with 1 photo"""
    student = Student()
    student.start("voice", photo_count=2, questions=1)
    student.record("Yes")
    version_before = student["widget_version"]

    student.click(student.app.sidebar.button[0])
    check_equal(student["stage"], "upload", "Stage after Restart")
    check_equal(student["max_questions_per_photo"], 1, "Questions per photo after Restart")
    number_box = student.app.sidebar.number_input(key="max_questions_per_photo")
    check_equal(number_box.value, 1, "Number shown in the sidebar after Restart")
    check_equal(student["uploads"], [None] * CONFIG["MAX_PHOTOS"], "Uploads after Restart")
    check_equal(len(student.app.file_uploader), CONFIG["MAX_PHOTOS"], "Empty upload slots after Restart")
    check_equal(student["messages"], [], "Conversation after Restart")
    check_equal(student["chat_mode"], None, "Chat mode after Restart")
    check(student["widget_version"] > version_before, "Widgets didn't get new keys after Restart")

    # A second session, by text this time, shouldn't contain anything from the first
    student.start("text", photo_count=1, questions=1)
    check("this image that's meaningful" in student["messages"][1]["content"], "The welcome isn't worded for one photo")
    do_whole_interview(student, photo_count=1, questions=1)
    check_summary_screen(student, photo_count=1)

    # Restart from the summary screen, with a field open
    student.click(student.pencil(0))
    student.click(student.app.sidebar.button[0])
    check_equal(student["stage"], "upload", "Stage after Restart from the summary")
    for name in ["summary", "summary_png", "editing", "goodbye"]:
        check(name not in student.app.session_state, f"{name!r} is left over after Restart")


NO_UNFINISHED_TURN = {"answer": None, "reply": None, "audio": None}


def check_turn_resumed(student, new_count, replies_before):
    """After an interrupted turn: did the change arrive, and did the interviewer still speak exactly once?"""
    check_equal(student.events, {}, "Planned interruptions that never happened")
    check_equal(student["max_questions_per_photo"], new_count, "Questions per photo, changed during the turn")
    check_equal(len(student.llm.replies), replies_before + 1, "The LLM is asked once per turn. Lines")
    check_equal(student["unfinished_turn"], NO_UNFINISHED_TURN, "Unfinished work after the turn")
    check_equal(student["interviewer_instruction"], None, "Instruction after the turn")


def scenario_voice_interrupted():
    """Voice chat: the sidebar changes during each slow step, and the turn still finishes, once"""
    student = Student()
    student.start("voice", photo_count=2, questions=5)

    def check_spoken_once():
        check_equal(student.speech_on_page(), [student.llm.replies[-1]], "Speech playing after an interruption")
        check_equal(student.speech.spoken, student.llm.replies, "Lines turned into speech")
        check_equal(student.played, student.llm.replies, "Lines played")

    answers = []
    for step_num, step in enumerate(["transcribe", "reply", "speech", "play"]):
        answers.append(f"An answer, interrupted during {step!r}")
        replies_before = len(student.llm.replies)
        student.change_questions_during(step, 6 + step_num)
        student.record(answers[-1])

        check_turn_resumed(student, 6 + step_num, replies_before)
        check_spoken_once()
        check_equal(student.speech.transcribed, answers, "Recordings transcribed")
        check_equal(student["messages"].count({"role": "user", "content": answers[-1]}), 1, "Times the answer was saved")
        check_equal(student["questions_asked"], step_num + 1, "Questions asked")

        # The turn is over, so another run shouldn't ask for or speak anything
        student.run()
        check_equal(student.speech_on_page(), [], "Speech playing after one more run")
        check_equal(len(student.llm.replies), replies_before + 1, "Lines after one more run")

    # At the start of a photo, where there's no answer
    replies_before = len(student.llm.replies)
    student.change_questions_during("reply", 3)
    student.click(student.skip_button())
    check_turn_resumed(student, 3, replies_before)
    check_spoken_once()
    check_equal(student["photo_num"], 1, "Photo number")

    # The last answer. The change, to 0 follow-up questions, makes this answer the last one, so the summary is next.
    student.change_questions_during("transcribe", 0)
    student.record("My last answer")
    check_equal(student["stage"], "summary", "Stage after the last answer")
    check_equal(student.speech.transcribed, answers + ["My last answer"], "Recordings transcribed")
    check_equal(student["messages"].count({"role": "user", "content": "My last answer"}), 1, "Times the answer was saved")
    check_equal(student["unfinished_turn"], NO_UNFINISHED_TURN, "Unfinished work after the interview")
    expected = ["WELCOME"] + ["CHAT"] * 4 + ["NEXT_PHOTO", "GOODBYE"]
    check_equal(instructions(student["messages"]), expected, "The interviewer's instructions, in order")


def scenario_text_interrupted():
    """Text chat: the sidebar changes while the reply is on its way, and it's still shown, once"""
    student = Student()
    student.start("text", photo_count=2, questions=5)
    expected_bubbles = [("assistant", student.llm.replies[-1])]

    # Stopped right after the LLM replies
    student.change_questions_during("reply", 6)
    student.type("First answer")
    check_turn_resumed(student, 6, replies_before=1)
    expected_bubbles += [("user", "First answer"), ("assistant", student.llm.replies[-1])]
    check_equal(student.bubbles(), expected_bubbles, "Chat bubbles after an interruption")

    # Stopped a little later: the reply is in chat_display, but not drawn yet
    real_get_reply = interview_screen.get_interviewer_reply

    def get_reply_then_change(*arguments, **named_arguments):  # Pass along whatever the app sends
        reply = real_get_reply(*arguments, **named_arguments)
        happen(student.events, "got reply")
        return reply

    student.change_questions_during("got reply", 7)
    with mock.patch("modules.interview_screen.get_interviewer_reply", side_effect=get_reply_then_change):
        student.type("Second answer")
    check_turn_resumed(student, 7, replies_before=2)
    expected_bubbles += [("user", "Second answer"), ("assistant", student.llm.replies[-1])]
    check_equal(student.bubbles(), expected_bubbles, "Chat bubbles after a later interruption")
    student.run()
    check_equal(student.bubbles(), expected_bubbles, "Chat bubbles after one more run")
    check_equal(len(student.app.chat_input), 1, "Typing boxes after an interruption")

    # Stopped while the reply is being typed out, after its first word. The unfinished reply isn't kept:
    # the next run asks the interviewer again, and only that second reply is shown and saved.
    replies_before = len(student.llm.replies)
    student.change_questions_during("streaming", 4)
    student.type("Third answer")
    check_equal(student["max_questions_per_photo"], 4, "Questions per photo, changed while the reply was typed out")
    check_equal(len(student.llm.replies), replies_before + 2, "Replies asked for, when one was cut off partway")
    expected_bubbles += [("user", "Third answer"), ("assistant", student.llm.replies[-1])]
    check_equal(student.bubbles(), expected_bubbles, "Chat bubbles after a reply was cut off partway")
    cut_off_reply = student.llm.replies[-2]
    check(cut_off_reply not in str(student["chat_display"]), "The cut-off reply was kept in chat_display")
    check_equal(student["unfinished_turn"], {"answer": None, "reply": None, "audio": None}, "Unfinished turn")
    check_equal(instructions(student["messages"]), ["WELCOME", "CHAT", "CHAT", "CHAT"], "Instructions so far")

    # At the start of a photo, where the interviewer speaks first
    student.change_questions_during("reply", 8)
    student.click(student.skip_button())
    check_turn_resumed(student, 8, replies_before=5)
    check_equal(student.bubbles(), [("assistant", student.llm.replies[-1])], "Chat bubbles for photo 2")
    check_equal(len(student.app.chat_input), 1, "Typing boxes at the start of photo 2")
    expected = ["WELCOME", "CHAT", "CHAT", "CHAT", "NEXT_PHOTO"]
    check_equal(instructions(student["messages"]), expected, "The interviewer's instructions, in order")


def scenario_turn_errors():
    """Voice chat: a service fails once, and Restart is pressed during a reply"""
    student = Student()
    student.start("voice", photo_count=1, questions=3)
    # Streamlit writes the full error to the terminal when the app crashes. We crash it on purpose, so keep that quiet.
    mock.patch.object(logging.getLogger("streamlit.error_util"), "disabled", True).start()

    def outage():
        raise RuntimeError("Made-up outage")

    def record_with_outage(step, words):
        """Record an answer while one service is down, and check that the app shows the error."""
        student.events[step] = outage
        try:
            student.record(words)
        except CheckFailed as problem:
            check("Made-up outage" in str(problem), f"The app failed in another way: {problem}")
        else:
            raise CheckFailed(f"No error on screen when {step!r} failed")

    # Making the speech fails. The next run speaks the saved reply, without asking the LLM again.
    record_with_outage("speech", "First answer")
    requests_before = len(student.llm.requests)
    student.run()
    check_equal(student.speech_on_page(), [student.llm.replies[-1]], "Speech playing after an outage")
    check_equal(student.played, student.llm.replies, "Lines played")
    check_equal(len(student.llm.requests), requests_before, "LLM requests after an outage")

    # Transcribing fails. That recording is dropped, so the student gets the mic back and can answer again.
    record_with_outage("transcribe", "Too short")
    student.run()
    check_equal(len(student.llm.requests), requests_before, "LLM requests after a failed recording")
    student.record("Second answer")
    check_equal(student.speech.transcribed, ["First answer", "Too short", "Second answer"], "Recordings transcribed")
    check_equal(student.played, student.llm.replies, "Lines played")

    # Restart during a reply forgets everything, including the reply that just arrived
    student.change_during("reply", student.app.sidebar.button[0], True)
    student.record("Third answer")
    check_equal(student.events, {}, "Planned interruptions that never happened")
    check_equal(student["stage"], "upload", "Stage after Restart")
    check_equal(student["messages"], [], "Conversation after Restart")
    check_equal(student["unfinished_turn"], NO_UNFINISHED_TURN, "Unfinished work after Restart")


def scenario_upload():
    """Upload screen: no photos, a file that isn't a photo, and slots filled out of order"""
    student = Student()
    student.click(student.button("Continue"))
    check_equal(student["stage"], "upload", "Stage after Continue with no photos")
    check_equal(len(student.app.warning), 1, "Warnings after Continue with no photos")
    check("at least one photo" in student.app.warning[0].value, "The warning doesn't ask for a photo")

    student.upload(0, file_bytes=b"This is not a photo")
    check_equal(len(student.app.error), 1, "Errors after uploading a file that isn't a photo")
    check_equal(student["uploads"][0], None, "Slot 1 after a file that isn't a photo")

    # Fill the last slot, then the middle one. The first still holds the bad file, which shouldn't count.
    student.upload(2)
    student.upload(1)
    check_equal(len(student.app.image), 2, "Photos on screen after two uploads")

    # Remove the last slot's photo (blue). Its photo and stored data should go, and its upload button come back, empty.
    student.click(student.app.button(key="remove_2"))
    check_equal(student["uploads"][2], None, "Slot 3 after Remove")
    check_equal(len(student.app.image), 1, "Photos on screen after Remove")
    check_equal([button.key for button in student.app.button if button.key], ["remove_1"], "Remove buttons left")
    new_uploader = student.app.file_uploader(key=f"uploader_2_{student['widget_version']}")
    check(not new_uploader.value, "The upload button came back still holding the removed file")
    student.run()  # One more run shouldn't bring the removed photo back
    check_equal(student["uploads"][2], None, "Slot 3 after Remove and another run")

    # Put a different photo (red) in that slot. The removed blue one shouldn't reach the interview.
    student.upload(2, file_bytes=make_photo_file("red"))
    student.click(student.button("Continue"))
    check_equal(student["stage"], "mode", "Stage after Continue")
    colors = [photo_color(photo) for photo in student["photos"]]
    check_equal(colors, [(0, 128, 0), (255, 0, 0)], "Photos in slot order (green, then the replacement red)")


def scenario_odd_replies():
    """A silent recording, a declined reply, and Markdown characters in the text goodbye"""
    student = Student()
    student.start("voice", photo_count=1, questions=3)
    student.record("   ")  # Transcribed as only spaces
    check_equal(student["messages"][-3]["content"], "[The student's recording was silent.]", "Message for a silent answer")
    student.llm.decline_next = True
    student.record("Something sensitive")
    check_equal(student.speech_on_page(), [CONFIG["FALLBACK_REPLY"]], "Speech after a declined reply")

    # Bubbles should show words exactly as written (NOTES.md, 2026-12-21). In Markdown, "$5 of your $" would
    # become a math formula.
    student = Student()
    student.start("text", photo_count=1, questions=0)
    goodbye = "You saved $5 of your $20. All the best!"
    student.llm.next_replies = [goodbye]
    student.click(student.skip_button())
    check_equal(student.bubbles(), [("assistant", goodbye)], "Goodbye bubble, drawn as plain text")


# ---------------------------------------------------------------------------------------------------------------------
# Running the scenarios
# ---------------------------------------------------------------------------------------------------------------------


def main():
    words = [argument for argument in sys.argv[1:] if argument != "--verbose"]
    if "--verbose" not in sys.argv:
        logger.remove()  # Turns off the app's log messages

    # globals() is a dictionary of everything defined in this file
    scenarios = {name: function for name, function in globals().items() if name.startswith("scenario_")}
    if words:
        scenarios = {name: function for name, function in scenarios.items() if any(word in name for word in words)}
    if not scenarios:
        print(f"No scenario matches {words}")
        return 1

    failures = 0
    for name, function in scenarios.items():
        title = f"{name.removeprefix('scenario_')}: {function.__doc__.strip()}"
        # Leave the real .env file, with its real API keys, unread
        mock.patch("dotenv.load_dotenv").start()
        # A safety net: if anything tries to use the network, fail rather than let it through
        mock.patch.object(socket.socket, "connect", side_effect=RuntimeError("The test tried to use the network")).start()
        try:
            function()
            print(f"PASS  {title}")
        except CheckFailed as problem:
            failures += 1
            # The line of the scenario that failed, to make it easy to find
            line = traceback.extract_tb(problem.__traceback__)[1].lineno
            print(f"FAIL  {title}\n      {problem}\n      (scenario line {line} of tests/flow_test.py)")
        except Exception:  # Something we didn't expect, like a button that isn't there. Show where it happened.
            failures += 1
            print(f"FAIL  {title}\n{traceback.format_exc()}")
        finally:
            mock.patch.stopall()  # Put back everything we swapped

    print(f"\n{len(scenarios) - failures} of {len(scenarios)} scenarios passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
