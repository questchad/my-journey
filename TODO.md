# TODO
Ideas for after this prototype.


* **Hands-free answers (no mic button).** The student just talks, and the app detects when they start and stop.
    * Plan: a custom Streamlit component (HTML/JavaScript) to replace `st.audio_input`. It plays the interviewer's audio, then listens. A browser voice activity detection (VAD) library, such as Silero VAD, finds the start and end of the answer, and the component hands the recording to Python, just as `st.audio_input` does now.
    * Considerations:
        * Don't listen while the interviewer is speaking, or the speakers' audio sounds like an answer.
        * Wait long enough (around 2-3 seconds of silence) before deciding the student is done, since students may pause to think. Keep an "I'm done" button as a backup.
        * Show "Listening…" status and a way to pause the mic.
        * Adding the VAD library is a new dependency, so it needs approval.
    * Backup: if the component approach doesn't work well (for example on Community Cloud), build a regular web app (a Python backend plus a JavaScript frontend) with full control over streaming audio.

* **Move on by voice.** Let the student tell the interviewer, in the voice chat, that they want to move on to the next photo. For the prototype, a "Skip to next photo" button does this instead.

* **Turn on refusal fallbacks.** Anthropic's safety checks occasionally decline a request, and then the interviewer says the canned `FALLBACK_REPLY`. Students may share hard experiences here, so it could happen more than in most apps. With server-side fallbacks on (`fallbacks: "default"` plus a beta flag), the API retries a declined request on another model within the same call. This needs a newer `anthropic` SDK than 0.85.

* **Consider using Opus for the summary only.** It's one request, the student is already waiting on a spinner, and staff may read the result. The conversation itself stays on Sonnet, where speed matters more. (Caching is per model, so the summary request wouldn't reuse the conversation's cache.)

* Keep trying other ElevenLabs models, voice settings. 
    * It sounds pretty AI to me right now. Prod would also balance latency and cost.
    * I switched to eleven_v4_turbo to reduce some artifacts in v2.5 (last words repeated occasionally etc). v4 is another option
    * Elevenlabs also offers Speech-to-Speech API which should reduce latency, but A) then it's controlling the LLM part, and B) we have to move off elevenlabs eventually. So it's not a first option.