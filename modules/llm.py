"""Talking to the LLM (Claude, through Anthropic's API).

The whole conversation lives in one list, st.session_state["messages"]. Each item is a message:
- "user": something from the student: a photo they uploaded, or their answer (typed in a text chat, or the transcript of what they said in a voice chat)
- "system": an instruction from this app to the interviewer, like "ask a follow-up question"
- "assistant": the interviewer's reply

The API doesn't remember anything between requests, so every request sends the whole list.
"""
import base64
import json
from time import perf_counter

import anthropic
from loguru import logger
import streamlit as st


@st.cache_resource()
def load_llm_client():
    """Create the Anthropic connection once and share it across reruns. Reads ANTHROPIC_API_KEY from the environment."""
    return anthropic.Anthropic()


def photo_message(photo, photo_num, photo_count):
    """A user message that shows the interviewer one of the student's photos.

    photo_num counts from 0, so we add 1 for the label: "[The student's photo 1 of 3]".
    """
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": f"[The student's photo {photo_num + 1} of {photo_count}]"},
            {
                "type": "image",
                "source": {
                    "type": "base64",  # The image is sent as text, encoded in base64
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(photo["jpeg"]).decode("utf-8"),
                },
            },
        ],
    }


def ask_interviewer(llm_client, config, messages, instruction):
    """Give the interviewer an instruction, get its reply, and add both to the conversation.

    Returns the reply text.
    """
    instruction_message = {"role": "system", "content": instruction}
    response = send_to_llm(llm_client, config, messages + [instruction_message])
    reply = reply_text(response)

    if reply:
        # Keep the whole response, not just its text: it can include the model's (hidden) thinking,
        # which the API asks us to send back unchanged
        assistant_message = {"role": "assistant", "content": response.content}
    else:
        reply = config["FALLBACK_REPLY"]
        assistant_message = {"role": "assistant", "content": reply}

    # Add to the conversation only after the request succeeds, so a failed request leaves no half-finished turn
    messages.extend([instruction_message, assistant_message])
    logger.info(f"Interviewer: {reply}")
    return reply


# The shape of the summary we ask for. With this, the API guarantees the reply is JSON in exactly this shape.
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "photo_words": {"type": "array", "items": {"type": "string"}},
        "overall_summary": {"type": "string"},
    },
    "required": ["photo_words", "overall_summary"],
    "additionalProperties": False,
}


def summarize_conversation(llm_client, config, messages):
    """Ask for one word per photo and a 1-2 sentence summary of the whole conversation.

    Returns a dict like {"photo_words": ["Family", "Robots"], "overall_summary": "You..."}.
    This request isn't added to the conversation. The summary screen passes the result to the
    interviewer's goodbye instead.
    """
    request = messages + [{"role": "system", "content": config["INSTRUCTION_SUMMARY"]}]
    response = send_to_llm(llm_client, config, request, output_format={"type": "json_schema", "schema": SUMMARY_SCHEMA})
    try:
        summary = json.loads(reply_text(response))
    except json.JSONDecodeError:
        logger.warning(f"Summary was not valid JSON: {response.content}")
        summary = {"photo_words": [], "overall_summary": ""}
    logger.info(f"Summary: {summary}")
    return summary


def send_to_llm(llm_client, config, messages, output_format=None):
    """Send the conversation to the LLM and return its response."""
    output_config = {"effort": config["LLM_EFFORT"]}  # How hard the model thinks before replying. "low" keeps replies quick.
    if output_format:
        output_config["format"] = output_format

    start = perf_counter()
    response = llm_client.messages.create(
        model=config["LLM_ID"],
        max_tokens=16000,
        system=config["SYSTEM_ROLE"],
        messages=messages,
        # Prompt caching: the API saves the start of the conversation (photos included) for a few minutes,
        # so the next request, which repeats it, is faster and cheaper
        cache_control={"type": "ephemeral"},
        output_config=output_config,
    )
    usage = response.usage
    logger.info(
        f"LLM: {perf_counter() - start:.1f} seconds. Tokens: {usage.input_tokens} new input, "
        f"{usage.cache_read_input_tokens} cached input, {usage.output_tokens} output"
    )
    return response


def reply_text(response):
    """The text of the LLM's reply, or "" if there isn't any (for example, if it declined to answer)."""
    if response.stop_reason == "refusal":
        logger.warning("LLM declined to respond (stop_reason: refusal)")
    # A response is a list of "blocks". Thinking blocks are hidden reasoning; we want the text blocks.
    return "".join(block.text for block in response.content if block.type == "text")
