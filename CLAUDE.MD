# Coding Standards
Prioritize readable code. Include frequent comments that unpack jargon. Collaborators may not be fluent in the programming languages used.

Avoid external dependencies. If there's a good reason to add a new package to the project, ask first and make the case.

# Architectural Decisions
Log decisions in NOTES.md as you work, including your changes to that as part of every commit. Add new entries at the top (newest first), directly under the intro.

NOTES.md here is for this project's decisions. Decisions about Claude Code setup (sandboxing, permissions, browser control, tools) go in `~/Projects/product-dev-general/NOTES.md` instead.

# Build and Test Instructions
Load changes in a local browser for testing. See README.md

To run Python yourself, call the project's virtual environment (made by `uv sync`) directly: `.venv/bin/python`, by its full path. For example, `.venv/bin/python --version`, or `.venv/bin/python -m compileall -q app.py modules` to check that every file compiles. This is the same Python that `uv run` uses.

To test the app yourself, run `.venv/bin/python tests/flow_test.py` (usage at the top of the file). It uses Streamlit's AppTest, which runs the app without a browser, with stand-ins for the Anthropic and ElevenLabs clients, because `.env` is hidden from the sandbox. It checks what the app does, not how it looks or sounds, so ask the user to check those by eye in their browser.

Before a test run you expect to take a long time (several minutes or more), if the user could check the same thing quickly by eye in their own browser, tell them. Don't ask with a question or a permission prompt; just say it and carry on. Say what you're about to test, roughly how long it will take, and how they could check it themselves in a minute or two. If they want to, they can say so, and you'll pause and wait for their result. A subagent can't talk to the user directly, so it sends this note to the main agent (SendMessage to main), and the main agent passes it on to the user straight away.

If desired capabilities are blocked, such as accessing a web resource or local bindings or bash operation, prompt user to check if the org settings' Bash Sandbox or Permissions may be the reason (explained in `~/Projects/product-dev-general/claude-code/settings-reference/org-settings.annotated.jsonc`).

# product-dev-general
Shared practices for all our projects. This line imports them, so they load automatically every session:
@~/Projects/product-dev-general/CLAUDE.md

# How to work
* Ask for permission and human review before committing a change.
* Edit files with the Edit tool, not with scripts (Python, heredocs, sed) run through Bash. The Edit tool shows a readable diff in the session, even when edits run without asking, and large Bash scripts trip Claude Code's permission checker ("parser aborted").
* When asked to change specific items, change only those. List other improvements you notice, with the reason for each, and let the user choose which to apply.

# Notes
Ignore all files in `archive/` folders. If you ever feel there's a need to go in there for a task or to get context, ask user permission first.
