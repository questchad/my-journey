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


def ask_interviewer(llm_client, config, messages, instruction, on_text=None):
    """Give the interviewer an instruction, get its reply, and add both to the conversation.

    Returns the reply text.

    on_text is optional: a function to call with the reply so far, each time more of it arrives, so a text chat
    can show the reply being typed out (see send_to_llm(), below). The returned text is still the final word:
    if the LLM declines partway, it's the fallback reply, not what was shown so far.
    """
    instruction_message = {"role": "system", "content": instruction}
    response = send_to_llm(llm_client, config, messages + [instruction_message], on_text=on_text)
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


def send_to_llm(llm_client, config, messages, output_format=None, on_text=None):
    """Send the conversation to the LLM and return its response.

    Normally we wait for the whole reply. If on_text is given, we "stream" instead: the API sends the reply in
    small pieces as the model writes it, and we call on_text(reply so far) after each piece.
    Either way, the response returned at the end is the same.
    """
    output_config = {"effort": config["LLM_EFFORT"]}  # How hard the model thinks before replying. "low" keeps replies quick.
    if output_format:
        output_config["format"] = output_format

    # The same request either way. (In Python, **request below means "pass each of these as a named argument".)
    request = {
        "model": config["LLM_ID"],
        "max_tokens": 16000,
        "system": config["SYSTEM_ROLE"],
        "messages": messages,
        # Prompt caching: the API saves the start of the conversation (photos included) for a few minutes,
        # so the next request, which repeats it, is faster and cheaper
        "cache_control": {"type": "ephemeral"},
        "output_config": output_config,
    }

    start = perf_counter()
    if on_text is None:
        response = llm_client.messages.create(**request)
    else:
        # "with" closes the connection when we're done, even if we're stopped partway
        with llm_client.messages.stream(**request) as stream:
            text_so_far = ""
            # text_stream gives only the reply's words. The model's hidden thinking comes first, and isn't included,
            # so there's still a pause before the first word.
            for piece in stream.text_stream:
                text_so_far += piece
                on_text(text_so_far)
            # The whole response, put together from the pieces: the same thing create() returns
            response = stream.get_final_message()
    usage = response.usage
    # A response is a list of "blocks": "thinking" (hidden reasoning) and "text" (the reply itself).
    # Logging the kinds, like "thinking, text", shows whether the model thought before replying. If reasoning ever
    # shows up in a reply and there's no "thinking" here, the model wrote its reasoning into the reply instead.
    block_types = ", ".join(block.type for block in response.content)
    logger.info(
        f"LLM: {perf_counter() - start:.1f} seconds. Tokens: {usage.input_tokens} new input, "
        f"{usage.cache_read_input_tokens} cached input, {usage.output_tokens} output. "
        f"Blocks: {block_types or 'none'}. Stop reason: {response.stop_reason}"
    )
    return response


def reply_text(response):
    """The text of the LLM's reply, or "" if there isn't any (for example, if it declined to answer)."""
    if response.stop_reason == "refusal":
        logger.warning("LLM declined to respond (stop_reason: refusal)")
    # A response is a list of "blocks". Thinking blocks are hidden reasoning; we want the text blocks.
    return "".join(block.text for block in response.content if block.type == "text")
