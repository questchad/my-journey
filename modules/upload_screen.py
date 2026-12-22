"""The upload screen: the student uploads up to 3 photos (MAX_PHOTOS in config.yml) of things that matter to them."""
import streamlit as st

from modules.image import process_image
from modules.utils import show_title

# CSS (styling) for this screen
UPLOAD_SCREEN_CSS = """
<style>
/* Hide the file uploader's hints about '200MB' and file types */
div[data-testid="stFileUploaderDropzoneInstructions"],
div[data-testid="stFileUploaderDropzone"] {
    display: none !important;
}
/* Center the upload buttons */
[data-testid="stFileUploaderDropzone"] {
    display: flex !important;
    justify-content: center !important;
    align-items: center !important;
}
/* Make uploaded photos fit their space without scrollbars.
   ".st-key-upload_grid" limits this to the grid's container (key="upload_grid" below),
   so it can't affect photos on the next screen while this screen is being cleared away. */
.st-key-upload_grid img {
    max-height: 185px;
    width: auto !important;
    max-width: 100%;
    border-radius: 18px;
}
</style>
"""


def show_upload_screen(config):
    show_title("My Journey", font_size=124)
    # The f before the text lets us fill in the number from config.yml, so it always matches the number of slots below.
    # "text-wrap: balance" asks the browser to make the lines about the same length, rather than filling each
    # line and leaving a few words alone on the last one.
    st.markdown(
        f"""<div style="text-align: center; font-size: 22px; text-wrap: balance">We want to get to know you. Please upload photos of up to {config["MAX_PHOTOS"]} things that matter to you. Please don't upload photos with people in them.</div>""",
        unsafe_allow_html=True,
    )
    st.markdown(UPLOAD_SCREEN_CSS, unsafe_allow_html=True)
    st.space(size="large")

    # One row of upload spots ("slots"), one column each. The key lets the CSS above target this row only.
    # Centering vertically lines up the upload buttons with the middle of any photos beside them.
    with st.container(key="upload_grid"):
        columns = st.columns(config["MAX_PHOTOS"], gap="medium", vertical_alignment="center")
        for slot, column in enumerate(columns):
            with column:
                show_upload_slot(slot, config)

    st.space(size="large")
    _, _, center, _, _ = st.columns(5)
    if center.button("Continue", width=150):
        # Keep only the slots that have a photo, in slot order (left to right)
        photos = [upload for upload in st.session_state["uploads"] if upload is not None]
        if photos:
            st.session_state["photos"] = photos
            st.session_state["stage"] = "mode"  # Next screen: choose voice or text
            st.rerun()
        else:
            st.warning("Please upload at least one photo before continuing.")


def show_upload_slot(slot, config):
    """One slot: either an upload button or the photo uploaded there."""
    upload = st.session_state["uploads"][slot]

    if upload is None:
        uploaded_file = st.file_uploader(
            label=f"Photo {slot + 1}",  # Not shown, but screen readers (for blind users) read it aloud
            label_visibility="hidden",
            type=config["IMAGE_TYPES"],
            key=f"uploader_{slot}_{st.session_state['widget_version']}",
        )
        if uploaded_file:
            processed = process_image(uploaded_file, slot, config)
            if processed is None:
                # The error stays on screen until the student removes the file and picks another
                st.error("Sorry, a problem occurred loading your image file. Could you try another image?")
            else:
                st.session_state["uploads"][slot] = {"image": processed["image"], "jpeg": processed["jpeg"]}
                st.rerun()  # Redraw, so the photo replaces the upload button
    else:
        with st.container(height=200, horizontal_alignment="center", vertical_alignment="center", border=False):
            st.image(upload["image"])
        # Lets the student take a photo back out, to pick a different one.
        # (Streamlit's uploader has its own X for this, but we stop drawing the uploader once it has a photo.)
        st.button(
            "Remove",
            icon=":material/close:",  # An X
            type="tertiary",  # Looks like plain text: no border or background
            width="stretch",  # As wide as the column, which centers it under the photo
            key=f"remove_{slot}",
            on_click=remove_upload,
            args=(slot,),  # What Streamlit passes to remove_upload()
        )


def remove_upload(slot):
    """Empty one slot, so its upload button comes back.

    This is a "callback": Streamlit runs it right when Remove is clicked, before rerunning the script.
    So the rerun already draws the empty slot, and we don't need an extra st.rerun().
    """
    # Forget the photo: both the version shown on screen and the JPEG for the LLM live in this one entry.
    # (st.session_state["photos"] is only filled in when the student presses Continue, so there's nothing to clear there.)
    st.session_state["uploads"][slot] = None
    # Give the uploaders new keys, so this slot's uploader starts empty. With its old key, Streamlit could
    # still be holding the removed file, and we'd load it straight back in.
    st.session_state["widget_version"] += 1
