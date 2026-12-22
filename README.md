# My Journey
A student uploads up to 3 photos of things that matter to them (no photos of people), then chats about each one with an AI interviewer, by voice or text. At the end they get a short summary they can edit.

# For agents
* See DESIGN-DOC.md and CLAUDE.md

# Reminders
* Components used 
    * Speech to Text (voice chat only): ElevenLabs API (ELEVENLABS_API_KEY_DEV key in .env)
    * LLM: Anthropic API (ANTHROPIC_API_KEY in .env)
    * Text to speech (voice chat only): ElevenLabs API (ELEVENLABS_API_KEY_DEV key in .env)
* Where things are
    * `app.py`: starts the app and switches between the four screens
    * `modules/upload_screen.py`, `modules/mode_screen.py` (choose voice or text), `modules/interview_screen.py`, `modules/summary_screen.py`: one file per screen
    * `modules/llm.py`, `modules/audio.py`, `modules/image.py`: talking to the LLM, speech, and photo processing
    * `config.yml`: settings and the prompts sent to the LLM
* Debug mode
    * Saves each image as sent to the LLM (JPG, optimized if necessary for `LLM_MAX_IMAGE_SIZE` and `LLM_MAX_IMAGE_DIMENSION`) to `final_image_<slot>.jpg`
* Global fonts etc: in `.streamlit/config.toml`

# Run locally
1. Install `uv` on your machine if necessary
2. In parent directory, run `uv sync`.
3. In this directory, in a terminal, run `uv run streamlit run app.py`. 
4. Open the link that's printed in the terminal in your browser.

Notes  
* Logs show up in the terminal
* To run in DEBUG mode locally, set `DEBUG: TRUE` in `config.yml`, or set the environment variable `YOUR_STORY_DEBUG_MODE=true` (which overrides config.yml)


# Test
Testing has two parts: an automated test for what the app does, and a check by eye for how it looks and sounds.

**1. Automated: `tests/flow_test.py`.** In this directory, run `uv run python tests/flow_test.py` (or `.venv/bin/python tests/flow_test.py`). It uses Streamlit's AppTest, which runs `app.py` inside Python, with no server and no browser, and lets the test press buttons and read what the app drew. The Anthropic and ElevenLabs clients are replaced with stand-ins ("fakes"), so it needs no API keys and costs nothing. It takes a few seconds, and covers uploading, moving between screens, the voice and text chats, skipping, editing the summary and Restart.

**2. By eye, in your browser.** Run the app (see Run locally) and check what the automated test can't see:
* Layout and styling, such as the text chat's bubbles and typing box, and the avatar
* Leftovers from the last screen being hidden while the next one loads
* Sound: the interviewer's voice plays, and stops when you answer, skip or restart
* The microphone, which the automated test has to step around, and picking a photo with the browser's file picker

**Why not test in a real browser automatically?** That means starting the Streamlit server, then driving a headless Chrome (a browser with no window) to click through it. It would also cover layout and styling, but it needs three things we don't have set up:
* Permission for the server to listen on a local port, which Claude Code's sandbox may block
* A headless Chrome and a script to drive it, a new tool for this project
* A way to start the real app with fake clients, since `.env` is hidden from the sandbox. That means changing the app just for testing.

The mistakes most likely in new Streamlit code are in callbacks, reruns and saved state, and AppTest catches those. The check by eye takes a couple of minutes. Headless Chrome is worth setting up only if we want visual checks to run unattended.


# Deploy on Streamlit Community Cloud

* The app is set up to deploy to Streamlit Community Cloud. The free plan allows 1 private app.
* The deployment is synchronized to the GitHub repo. When a new PR is merged to `main`, the deployed web app is updated. So if you want to change the deployed version, just merge a PR!.
* To manage the deployed web app, visit https://share.streamlit.io/. 
    - Always ensure the app is Private, not Public. Only specified people should be able to access
    - You determine who has access to the app
    - The app admin includes the secrets needed `ANTHROPIC_API_KEY` and `ELEVENLABS_API_KEY_DEV` under the UI's app Settings/Secrets, which exposes environment variables just like the local app uses
    - To run in DEBUG mode, set the secret `YOUR_STORY_DEBUG_MODE` to `true` in the Admin UI (`false` turns it off)
    - Logs show up in the right sidebar, click Manage app on bottom right