# Notes
Decisions made while building this prototype, newest first. For what the app does and why, see DESIGN-DOC.md.

## 2026-12-22: The student's words are logged in both chat modes
The log showed the student's words only in voice chats, because the one line that logged them was in the speech-to-text step (`transcribe()`), which a text chat never runs. Now `handle_answer()`, where both modes meet, logs "Student: ...". The skip button logs its message the same way, since it doesn't go through `handle_answer()`. The "STT:" line is timing only, so a voice chat doesn't log the words twice.

## 2026-12-22: The interviewer's reasoning showed up in a reply; the prompt now forbids it
A tester's text chat showed "The student alluded to a hard time, so a gentle invitation to share is appropriate." above the interviewer's question. It wasn't hidden thinking getting through: `reply_text()` and the streaming code only use text blocks. The model wrote the sentence in the reply itself.

**Likely cause** (from the logs' token counts, not proven): with `LLM_EFFORT: low` the model doesn't think before every reply. That turn's output was about the size of its visible text, so it probably skipped thinking and reasoned in the reply instead. This corrects the 2026-11-30 note that Sonnet 5.5 thinks before every reply. The prompts also never said that the reply goes straight to the student, and they describe the student in the third person, which the leaked sentence copied.

**Fix:** a new section at the end of `SYSTEM_ROLE` says every word of the reply is shown or spoken to the student, so it must hold only the interviewer's words. This makes a leak less likely, but can't rule it out. It applies to voice chats too, where a leak would be spoken aloud.

**To diagnose a repeat:** the "LLM:" log line now ends with the response's block types (like "thinking, text") and its stop reason.

**Not done:**
- Raising `LLM_EFFORT` to medium: slower replies. Try it if leaks continue.
- Removing leaked reasoning in code: there's no reliable way to tell it from a real reply, and streaming shows the words before a check could run.

## 2026-12-22: The text chat is a fragment, so sending a message doesn't redraw the whole screen
Sending a message in the text chat made the whole screen flash and jump to the top. Every message reran the whole script, and the rule that hides leftovers (`[data-stale="true"]`, 2026-11-30 entry) hid the title, photo and chat until each was redrawn. With everything hidden the page had no height, so the browser scrolled to the top.

**Fix:** the chat, typing box and skip button are in `show_text_chat_and_skip()`, an `@st.fragment`. A widget inside a fragment reruns only the fragment, so the title and photo are never touched. Details:
- Moving on still redraws everything: `st.rerun()` inside a fragment reruns the whole app by default. `handle_answer()` and the skip button rely on that.
- The skip button is inside the fragment, so pressing it is handled right away. Outside, a press would first rerun the whole script, interviewer's turn included, before reaching the button's code.
- A fragment can't draw into containers made outside it, so the chat and typing areas are made inside.
- Voice chat isn't a fragment: each answer there already has a spinner and new audio.
- **Not covered by the automated test.** AppTest reruns the whole script each time, so it never runs the fragment by itself. Check by eye after changes here.

**Also:** the summary's per-photo text is now "a single keyword or short phrase, 2 words at most", one idea, not two keywords joined by a comma (`INSTRUCTION_SUMMARY`). The upload screen's intro ends "Please don't upload photos with people in them", and uses `text-wrap: balance` for even line lengths.

## 2026-12-22: Student messages on the right, 1 or 2 words per photo, and a quieter summary screen
**The student's messages sit on the right in the text chat, with no avatar,** as in most messaging apps (iMessage, WhatsApp, ChatGPT). Details:
- Alignment is native: `st.chat_message("user", width="content")` inside `st.container(horizontal_alignment="right")`.
- `st.chat_message` always draws an avatar, so CSS hides the student's (`data-testid="stChatMessageAvatarUser"`, not an official API). If that stops matching, the icon comes back on the bubble's left.
- A long answer is capped at 85% of the chat's width. The cap is on the bubble's wrapper (`stLayoutWrapper`), not the bubble. The wrapper is exactly as wide as the bubble's text, so a percentage on the bubble measured against its own text, and squeezed even two words onto two lines.

**The summary asks for 1 or 2 words per photo** (`INSTRUCTION_SUMMARY`), not exactly one. Names in the code are unchanged (`photo_words`).

**Summary screen:** an empty word shows only its pencil (with a tooltip), not "Add a word". The on-screen line inviting the student to edit is gone. The interviewer's goodbye says it instead (`INSTRUCTION_GOODBYE`). In a text chat, the goodbye bubble is above the photos, so the student reads it first: `show_summary_screen()` reserves an empty `st.container()` under the title, and `say_goodbye()` fills it at the end, because the goodbye is the slow step and the photos shouldn't wait for it. The photos move down when it arrives.

## 2026-12-22: Text chat layout: typing box under the chat, and a quiet skip button
In testing, the eye went to the skip button before the typing box, and the typing box, pinned to the bottom of the window, was far from the interviewer's message. Changes:
- **The typing box sits right under the chat.** `st.chat_input` is pinned to the window bottom only when called outside any container. It's now called inside `st.container(key="interview_typing")`, so it's drawn in place. `show_text_chat()` reserves the chat and typing areas first, then fills them in whichever order the turn needs.
- **The chat box is only as tall as its messages, up to `TEXT_CHAT_HEIGHT`.** Streamlit keeps a chat container scrolled to the newest message only if it has a fixed height, so Python still sets one, and `TEXT_CHAT_CSS` loosens it into a maximum. The fixed height is on two elements: the keyed block, and a wrapper (`data-testid="stLayoutWrapper"`) that also holds it as a flex-basis, which wins over `height`. Overriding `height` alone did nothing. Found by reading Streamlit 1.65's frontend code, so check it after upgrades. The box also has padding on the right, so the scroll bar doesn't cover the text.
- **The skip button is gray, at the bottom right, in both chat modes** (`SKIP_BUTTON_CSS`), with extra space above it in the text chat. It's there if needed but rarely used, so it should be the last thing the eye reaches. Tried and dropped: a borderless text link on the left.
- **Labels: "Skip to next photo", and "Finish exercise now" on the last photo.** "Skip this photo" (tried the same day) left it unclear whether answers already given about the photo would be thrown away. They aren't.
- This replaces the pinned-box trade-off in the 2026-12-21 entry (the photo title pushed off the top of a short window).

## 2026-12-22: Experiment: the text chat types out the interviewer's reply as it arrives
In a text chat, the interviewer's lines are now "streamed": `send_to_llm()` uses the SDK's `messages.stream()` when given an `on_text` function, and calls it with the reply so far after each piece. The chat bubble redraws an `st.empty()` spot with `st.text` each time. Not `st.write_stream`, which draws Markdown and would turn "$5 of my $20" into a formula. Details:
- **Text chat's interview lines only.** Voice needs the whole reply to make speech, the summary is one JSON reply, and the goodbye bubble still arrives all at once.
- **The stored response is unchanged.** `get_final_message()` returns what `create()` did, so `messages`, prompt caching and the logging work as before.
- **The pause before the first word stays.** The model thinks first, and thinking isn't streamed. A spinner shows under the words until the reply is complete.
- **Accepted trade-off:** each redraw is an `st.` command, so a sidebar change can stop a reply while it's being typed out. The unfinished reply isn't kept, and the next run asks again, so the tester sees a different reply start over (and one LLM request is wasted). Only the sidebar can do this, and it's for testing. A stop after the last piece still resumes without asking again (entry below, "The interviewer's turn survives an interrupted run").
- **A declined reply** is only known when the stream ends, so the bubble's final redraw replaces any partial text with `FALLBACK_REPLY`.
- **Not checked by the automated test:** how the typing looks, and whether the chat box keeps scrolling down as a bubble grows. The test does check which requests stream, and the cut-off case.

## 2026-12-22: Poppins bundled for the download image, to match the screen
The download PNG is now drawn in Poppins (`assets/fonts/Poppins-Regular.ttf`, about 160 KB), the font the app uses on screen (`.streamlit/config.toml`). It replaces Pillow's built-in font. On screen the browser fetches Poppins from Google, but Pillow draws the PNG on the server and needs the file in the project. It's a font file, not a package, so there's no new dependency. Its license, `assets/fonts/OFL.txt` (SIL Open Font License), must stay beside it. Details:
- **Why not Noto Sans,** which we tried first for its wider coverage (it adds Vietnamese, Cyrillic and Greek): the download didn't match the screen. Matching matters more, because the audience is English-speaking, with some Spanish.
- **What Poppins draws** (tested): English, Spanish (ñ, accents, ¿, ¡), French, German and Portuguese letters, curly quotes and dashes, and Devanagari (Hindi). Not emoji, Vietnamese, Cyrillic, Greek, Chinese or Arabic; those show as boxes. Hindi letters are drawn, but Pillow may not join them correctly without an extra library (libraqm), which we haven't checked.
- **Wrapping by measuring.** `wrap_text()` in `modules/image.py` measures each line in pixels, replacing `textwrap` and its guess of 17 pixels per character, which was tuned for the old font. A word too long for a line is cut into pieces. Changing the font later means changing only `SUMMARY_IMAGE_FONT`.
- **Two weights, as on screen.** `Poppins-SemiBold.ttf` (weight 600) draws the words under the photos, and `Poppins-Regular.ttf` the overall summary. Both cover the same characters.
- Downloaded by hand from Google Fonts: the sandbox's network allow list doesn't include a font host.

## 2026-12-22: A Remove button under each uploaded photo, and bigger voice/text buttons
**Remove.** Streamlit's uploader has its own X for removing a file, but we stop drawing the uploader once its slot has a photo, so that X is never on screen. Each photo now has a `tertiary` "Remove" button with an X icon under it. Its callback, `remove_upload()`, sets the slot's entry in `uploads` to `None` (that one entry holds both the display image and the JPEG for the LLM) and raises `widget_version`, so the slot's uploader comes back with a new key, empty. Trade-off: raising `widget_version` renews every uploader's key, so an error showing in another slot (a file that wasn't a photo) is cleared too. Not done: an X over the photo's corner, which needs CSS positioning on top of Streamlit's layout.

**Bigger buttons on the mode screen.** CSS scoped to `key="mode_buttons"` makes them taller, with larger text and icons. The icon rule targets `data-testid="stIconMaterial"`, which isn't an official API, so check it after Streamlit upgrades.

**The sidebar already starts closed:** `initial_sidebar_state="collapsed"` in `st.set_page_config` (app.py). No change needed.

## 2026-12-22: The interviewer's turn survives an interrupted run
Streamlit stops a run partway when the sidebar's "Follow-up questions per photo" box changes, at the next `st.` command (even reading `st.session_state`). During the interviewer's turn that could lose the student's recording, leave a reply unspoken, or ask the LLM twice. The second case put a `system` message right after an `assistant` message, which the API rejects. It affected text chats too.

**Fix: `st.session_state["unfinished_turn"]`**, a dictionary with `answer`, `reply` and `audio`. Each slow step (transcribing, the LLM, text to speech) saves its result there with plain Python, which Streamlit can't interrupt, before the next `st.` command. A new run skips the steps already done. This is the approach the goodbye already used (entry below, "The summary is editable"). Details:
- It's the interviewer's turn if an instruction is waiting or a reply is saved (`is_interviewers_turn()`).
- The recording stays in `new_recording` until its words are saved. If transcribing fails, the recording is dropped (`transcribe_or_discard()`), so a recording the service always rejects can't block the mic for good.
- Rejected: turning off the sidebar box while the interviewer prepares. No rerun follows a reply, so the box would stay off for nearly the whole interview.

**Known limits:**
- Changing the sidebar while a line is being spoken still cuts it off, and it isn't replayed: every run stops audio.
- `handle_answer()` uses `st.session_state` several times with nothing slow between, so an interruption there is possible but very unlikely.
- On the summary screen, an interruption right after the summary request loses the result, and it's requested again.
- A browser tab left open from before this change gets a `KeyError` for `unfinished_turn`. Reloading fixes it.

**Tests** (`voice_interrupted`, `text_interrupted`, `turn_errors` in `tests/flow_test.py`) send Streamlit a real rerun request during a fake service call. They use Streamlit internals (`script_requests`, `_widget_state`), so check them after upgrades.

**Also:** the CSS rule that hides leftover chat bubbles moved from `modules/interview_screen.py` into `apply_app_styles()`, beside the other `data-stale` rule. It keeps its `.st-key-interview_chat` scope.

## 2026-12-21: Automated test with Streamlit's AppTest, not a headless browser
`tests/flow_test.py` runs the whole flow (upload, mode, interview, summary) in voice and text mode, plus skipping, editing the summary, Restart and some odd cases. Run it with `.venv/bin/python tests/flow_test.py`. It's a plain script: no pytest, no new packages.

**Why AppTest.** It runs `app.py` inside Python, with no server and no browser, so it works in Claude Code's sandbox as it is. A real browser test (Streamlit server plus headless Chrome) would also cover layout and CSS, but needs permission to listen on a local port, a headless Chrome and a driver script, and a test-only way to start the app with fake clients. Looks and sound are checked by eye instead (README, "Test").

**Fake clients.** `.env` is hidden from the sandbox, so the test swaps `anthropic.Anthropic` and `modules.audio.ElevenLabs` for stand-ins that reply instantly and record each request. Details:
- The fakes reject argument names the real libraries wouldn't accept, so a misspelled argument still fails.
- `load_dotenv` is patched so `.env` is never read, and any network connection raises an error.
- After every run, the test checks the API's rule that each `system` message comes right after a `user` message.

**The mic is the one widget AppTest can't use.** Streamlit sends a recording to the app the same way as an uploaded file, so the test replaces the mic in AppTest's element tree with a file uploader carrying the mic's id. Streamlit then calls the real `save_recording()` callback. This relies on AppTest's internals, so check it after Streamlit upgrades. Photo uploads go through the real `st.file_uploader` and `process_image()`.

**Bug it found:** the text chat's goodbye bubble on the summary screen used `st.markdown`. It now uses `st.text`, like the interview's bubbles (entry below).

## 2026-12-21: Changes after user testing: My Journey, 3 photos, voice or text, editable summary
**Renamed to My Journey** (it was Your Journey; the project name was `your-story`). Not renamed: the `YOUR_STORY_DEBUG_MODE` environment variable, because the deployed app's secret uses that name, and the GitHub repo.

**Up to 3 photos of things that matter, with no age ranges.** `MAX_PHOTOS` in `config.yml` replaces `IMAGE_CAPTIONS`, and sets both the number of upload slots and the number in the upload prompt. A photo is now `{"image", "jpeg"}` with no `caption`. The interviewer sees "[The student's photo 1 of 3]", the interview title is "Photo 1 of 3", and the prompts lost their `[[AGE FOR IMAGE]]` placeholder. The upload prompt asks for no photos of people, so the prompts' example identification changed to "a basketball court in a city". The "People" section of `INSTRUCTION_CHAT` is unchanged: students may still talk about people.

**A fourth stage, `mode`, between upload and interview** (`modules/mode_screen.py`). The choice is kept in `st.session_state["chat_mode"]` (`"voice"` or `"text"`). Voice works as before.

**Text chat uses Streamlit's built-in chat elements.** `st.chat_message` for the bubbles, and `st.chat_input` with an `on_submit` callback, which mirrors the mic's `on_change` callback (entry below, "Handle each answer in one run"). Details:
- `chat_display` is a second list, holding only what the text chat shows for the current photo. `messages` can't be drawn directly: it also holds hidden instructions and the API's raw reply blocks.
- The bubbles sit in a fixed-height container (`TEXT_CHAT_HEIGHT`), which Streamlit keeps scrolled to the newest message. The typing box is pinned to the bottom of the window. Trade-off: with a pinned box Streamlit keeps the whole page scrolled to the bottom, so on a short window the "Photo 1 of 3" title can be off the top.
- Bubbles show text with `st.text`, not Markdown, so "$5 of my $20" isn't turned into a formula.
- Streamlit marks leftover text `data-stale="true"` but not the bubble around it, so a CSS rule scoped to the chat container hides any bubble with nothing fresh inside. Like the other rule in `apply_app_styles()`, where it now lives, it relies on `data-stale`, which isn't an official API.
- No speech calls in text mode: no transcribing, no text to speech, and `stop_audio()` is skipped.
- The avatar is `assets/qb-avatar.svg`: the mark from `assets/raw/qb-logo.svg` without the words, in white so it shows on the dark background. The file must start with `<svg`, or Streamlit doesn't treat it as an SVG.

**The summary is editable by clicking the text.** Each word and the summary paragraph is a `tertiary` button (it looks like plain text) with a pencil icon after it. Clicking swaps it for a text field in a small `st.form` with Done and Cancel. Chosen over always-visible fields (looks like a form to fill in), `st.popover` (the field floats away from the text) and `st.data_editor` (looks like a spreadsheet). Details:
- One piece is edited at a time. While a field is open, the other pencils and Download are disabled, so nothing typed is lost or left out of the download.
- The download PNG is rebuilt whenever an edit changes the text. Long words are drawn in a smaller font so they fit their photo's width.
- The student's text never goes into raw HTML, and Markdown characters in it are escaped.
- The goodbye is kept in `st.session_state["goodbye"]`, because edits rerun the screen: it's requested once, spoken once (voice) or redrawn as a chat bubble each run (text). In voice mode, clicking a pencil while the goodbye plays cuts it off, since every run stops audio.
- Known limit: Pillow's built-in font draws few characters, so typed emoji or other alphabets may show as boxes in the PNG. (Since replaced by Poppins: see the 2026-12-22 entry above.)

## 2026-12-01: eleven_v4_turbo for the interviewer's voice, with a new voice
`TTS_MODEL` in `config.yml` is `eleven_v4_turbo` again, replacing `eleven_flash_v2_5` (the two entries below, "Back to eleven_flash_v2_5" and "Try eleven_v4_turbo"). The reason, from TODO.md: fewer glitches than v2.5, such as the last words being spoken twice. `VOICE_ID` changed in the same commit (98e0a9e) to `WZlYpi1yf6zJhNWXih74`, labeled "Hope" in the config's comment; it was `DODLEQrClDo8wCz460ld` ("Lauren"). Text normalization stays on. This entry was written on 2026-12-22, from the commit and TODO.md.

## 2026-11-30: Questions per photo is a sidebar setting, kept across Restart
`st.number_input(key="max_questions_per_photo")` in the sidebar replaces the fixed `MAX_QUESTIONS_PER_IMAGE`, which is now only its starting value. `start_fresh_session()` saves it before clearing session state and puts it back after, so it survives Restart. Reloading the page starts a new Streamlit session, so it goes back to the config value. Restart is now an `on_click` callback: Streamlit doesn't allow setting a widget's value after the widget is drawn in the same run, and the setting box is drawn above the Restart button. Callbacks run before anything is drawn.

## 2026-11-30: Back to eleven_flash_v2_5 for the interviewer's voice
After testing `eleven_v4_turbo` (entry below), we went back to `eleven_flash_v2_5`, because its voice sounded better. Text normalization stays on (`TTS_TEXT_NORMALIZATION: "on"`). The occasional repeated last words may come back. Trying other TTS models is in TODO.md.

## 2026-11-30: Try eleven_v4_turbo for the interviewer's voice, with text normalization on
`eleven_flash_v2_5` sometimes spoke the last few words twice ("that right, that right"). The logged text was correct, and our player can only repeat a whole clip, so the repeat is probably in the generated audio. Trying `eleven_v4_turbo`, which ElevenLabs' models page calls its most expressive real-time model, at about the same speed (~100ms). Also turned on `apply_text_normalization` (`TTS_TEXT_NORMALIZATION: "on"`), because Flash v2.5 doesn't spell out numbers like "11-15" by default. In config.yml, "on" must stay in quotes: YAML reads a bare `on` as true/false rather than as text. If v4 Turbo doesn't work with the standard text-to-speech request, or the repeats continue, try `eleven_multilingual_v2` (steadier, slower).

## 2026-11-30: Handle each answer in one run, using a mic callback
Submitting a recording used to take two runs, each with its own spinner: one to transcribe, then a rerun to get the LLM reply and speech. That showed up as a double flicker on Community Cloud. Now `st.audio_input` has an `on_change` callback, `save_recording()`, which Streamlit runs before the next run. It only stores the recording in `st.session_state["new_recording"]` and raises `widget_version`, so the next mic starts empty. The next run transcribes, asks the LLM and makes the speech under one spinner. A second run still happens when the answer finishes a photo, because the next photo (or the summary) needs a fresh screen.

## 2026-11-30: Stop the interviewer's speech at the start of every run
The old audio player stays on the page as a hidden leftover while the next run does slow work (LLM, speech), and hiding doesn't silence it. So "Skip to next photo" and "Finish" let the interviewer keep talking into the next screen. `stop_audio()` runs first in every run and pauses all `<audio>` elements, using `st.html(..., unsafe_allow_javascript=True)`, the app's first JavaScript. `st.html` isn't put in an iframe, so the script can reach the page's audio players. Streamlit 1.65 runs its scripts only when the HTML text changes (checked in its frontend code), so a unique id in a comment makes each run's script new. Every rerun means the student acted, so stopping on every run also covers Restart and a student answering while the interviewer is still talking.

## 2026-11-30: Scope each screen's CSS to a keyed container
A screen's `<style>` element stays on the page as a leftover until the next screen's run finishes. Hiding leftovers (below) doesn't stop their CSS from applying. So the upload screen's photo rule (`max-height: 185px`) shrank the first interview photo until the interviewer finished speaking. Now each screen's photo CSS targets only its own container: `st.container(key="upload_grid")` gets the class `.st-key-upload_grid`, and the CSS uses that class. Do the same for any new per-screen CSS.

## 2026-11-30: Hide the previous screen with CSS
While Streamlit reruns the script, elements from the previous run that haven't been redrawn yet stay on the page, grayed out, with the attribute `data-stale="true"` (confirmed in Streamlit 1.65's frontend code). One CSS rule in `apply_app_styles()` hides them: `[data-stale="true"] { display: none }`. This replaces the `st.empty()` placeholder that was emptied at the start of each run, which didn't work after the rewrite. Trade-off: during any rerun, not just screen changes, anything not yet redrawn disappears briefly instead of fading. Watch for this after Streamlit upgrades, because `data-stale` isn't an official, documented API.

## 2026-11-30: Rewrite for simplicity, and finish the prototype flow
**Anthropic SDK instead of LangChain.** The conversation is a plain list in `st.session_state["messages"]`, sent whole to `client.messages.create` each turn. LangChain's agent kept the history in a hidden memory store shared by all users, keyed by a thread ID. Dropped with it: Ollama, local Whisper (which pulled in PyTorch, and couldn't run on Community Cloud anyway), sounddevice, soundfile, mutagen. The app now uses ElevenLabs for both speech directions, and Claude only.

**Instructions are mid-conversation `system` messages.** "Ask a follow-up", "move to the next photo" and so on are sent with `role: "system"`, so `user` messages hold only the student's photos and words. The API requires each system message to come right after a user message. That's why "Skip to next photo" adds a user message (`SKIP_MESSAGE`): without it, a skip would leave the interviewer's question as the last message. The interviewer's replies are stored as the full response content (including hidden thinking blocks), as the API asks.

**No `sleep()` while audio plays.** Each run ends with the hidden audio player and the mic both on screen, and there's no `st.rerun()` after playing, so the audio isn't cut off. The next rerun happens only when the student submits a recording or presses a button. Trade-off: the student can start recording while the interviewer is still speaking. This replaces the welcome A/B stages and the audio-length calculation. Not yet tested on Community Cloud, where the old sleep approach took a lot of work to get right.

**Three stages: `upload`, `interview`, `summary`.** One file per screen in `modules/`. Photos are a list of dicts (`caption`, `image` for display, `jpeg` for the LLM), indexed from 0, which replaces the `image_for_llm_<1-4>` keys whose 1-based numbering caused the "Age 11-15" bug. Whose turn it is in the interview is tracked by `interviewer_instruction` (set = interviewer speaks next).

**"Is that right?" doesn't count as a question.** Each photo gets the identification question plus up to `MAX_QUESTIONS_PER_IMAGE` follow-ups. The "Skip to next photo" button says "Finish" on the last photo. A recording in progress when it's pressed is discarded.

**Summary.** One request with structured output (`output_config.format`, a JSON schema) returns one word per photo and a 1-2 sentence overall summary. It isn't stored in the conversation. Instead, the goodbye instruction includes what's on screen, so the interviewer can refer to it. The download is a PNG drawn with Pillow (no new dependency), using Pillow's built-in font, which covers a limited character set.

**Restart** clears all of session state, except `widget_version`, a counter in every widget key. Raising it gives every uploader and mic a new key, so Streamlit draws them empty.

**Smaller choices.** `LLM_EFFORT: low` keeps replies quick (Sonnet 5.5 thinks before every reply, and its default effort is high). Top-level `cache_control` turns on prompt caching, since every request repeats the whole conversation and its photos. Photos are rotated upright from their EXIF data. The `platform.system()` log flushing was dropped: because of a bug it never ran, so the app has always worked without it. If Community Cloud logs turn out to be missing or delayed, bring it back.

## 2026-11-30: Separate config settings for the speech models
`TTS_MODEL` (text to speech, the interviewer's voice) and `STT_MODEL` (speech to text, transcribing the student) are now two settings in `config.yml`. Before, the TTS model was stored under the name `STT_MODEL`, and the STT model was hard-coded in `app.py`.
