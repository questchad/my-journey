import io

from loguru import logger
from PIL import Image, ImageDraw, ImageFont, ImageOps

# The font for the download image: Poppins, the same font the app uses on screen (set in .streamlit/config.toml),
# so the download matches what the student saw. It's a free font; its license is beside it, in OFL.txt.
# On screen, the browser fetches Poppins from Google. This image is drawn here, by Python, which can only use
# a font file kept in the project.
# It covers English, Spanish and other Western European languages (accents, ñ, ¿, ¡), and Hindi.
# It doesn't cover emoji, Vietnamese, Cyrillic, Greek, Chinese or Arabic, which show as boxes.
# The path is relative to the folder the app runs from, like "config.yml".
SUMMARY_IMAGE_FONT = "assets/fonts/Poppins-Regular.ttf"  # For the overall summary
# A bolder version ("weight" 600) for the word under each photo, as on the summary screen
SUMMARY_IMAGE_WORD_FONT = "assets/fonts/Poppins-SemiBold.ttf"


def process_image(uploaded_file, slot, config):
    """Prepare an uploaded photo for display on screen and for the LLM.

    Returns a dict with two versions of the photo, or None if the file can't be opened as an image:
    - "image": for display (a PIL Image, uprighted)
    - "jpeg": for the LLM (JPEG bytes, shrunk if needed to fit the API's size limits)
    """
    # Open the file. This also checks that it's an image type PIL supports.
    # https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html
    try:
        img = Image.open(uploaded_file)
        # Phone photos are often stored sideways, with a note (EXIF data) saying which way is up.
        # Apply that note, so both the screen and the LLM see the photo upright.
        # (This is inside "try" because it's the first step that reads the whole file, so it can find problems open() missed.)
        img = ImageOps.exif_transpose(img)
    except Exception as e:
        logger.warning(f"Could not open uploaded image: {e}")
        return None

    display_image = img.copy()  # Keep an unmodified copy for display; the steps below shrink img

    # Image for LLM: JPEG, with no transparency (JPEG can't store it)
    if img.mode != "RGB":
        logger.info("Converting image to RGB")
        img = img.convert("RGB")

    # Shrink the image if its width or height is too big. This is usually enough to get it under LLM_MAX_IMAGE_SIZE.
    if max(img.size) > config["LLM_MAX_IMAGE_DIMENSION"]:
        original_size = img.size
        # thumbnail() shrinks the image to fit inside this box, keeping its proportions
        img.thumbnail((config["LLM_MAX_IMAGE_DIMENSION"], config["LLM_MAX_IMAGE_DIMENSION"]), Image.Resampling.LANCZOS)
        logger.info(f"Resized uploaded image from {original_size} to {img.size}, enforcing max image dimension={config['LLM_MAX_IMAGE_DIMENSION']}")

    # Save as JPEG. If the file is still too big, lower the quality step by step, then shrink further.
    quality = 90
    buffer = io.BytesIO()  # A "virtual file" in memory
    while True:
        buffer.seek(0)  # Move the "cursor" back to the start of the virtual file
        buffer.truncate()  # Erase what's there, from any earlier pass through this loop
        img.save(buffer, format="JPEG", optimize=True, quality=quality)

        size_mb = buffer.tell() / (1024 * 1024)
        if size_mb <= config["LLM_MAX_IMAGE_SIZE"]:
            logger.info(f"Image is compatible with max image size: {size_mb:.2f} MB. Dimensions: {img.size}")
            break

        logger.info(f"Image is {size_mb:.2f} MB, over the max of {config['LLM_MAX_IMAGE_SIZE']} MB. Optimizing")
        quality -= 15
        if quality >= config["LLM_MIN_JPG_QUALITY"]:
            logger.info(f"Reducing JPG quality to {quality}")
        else:
            # Quality can't go lower, so shrink the image by 25% instead
            quality = config["LLM_MIN_JPG_QUALITY"]
            original_size = img.size
            new_max_dimension = 0.75 * max(img.size)
            img.thumbnail((new_max_dimension, new_max_dimension), Image.Resampling.LANCZOS)
            logger.info(f"Reducing image dimensions from {original_size} to {img.size}")

    if config["DEBUG"]:
        img.save(f"final_image_{slot}.jpg")
        logger.info(f"Saved the image sent to the LLM to 'final_image_{slot}.jpg'")

    return {"image": display_image, "jpeg": buffer.getvalue()}


def make_summary_image(photos, photo_words, overall_summary):
    """Draw the summary screen as a PNG for the student to download.

    The photos sit in a row with one word under each, and the overall summary below. Returns PNG bytes.
    """
    # Sizes in pixels
    photo_box = 360  # Each photo is shrunk to fit inside a square this size
    gap = 40  # Between photos
    margin = 60  # Around the edges
    word_font_size = 44  # The usual size of the word under each photo. Long words are drawn smaller (see below).
    smallest_word_font_size = 14
    summary_font = ImageFont.truetype(SUMMARY_IMAGE_FONT, size=32)
    summary_line_height = 44

    # Shrink copies of the photos to fit the box
    thumbnails = []
    for photo in photos:
        small_photo = photo["image"].convert("RGB")  # convert() makes a copy, so the original isn't changed
        small_photo.thumbnail((photo_box, photo_box))  # Shrink to fit the box, keeping proportions
        thumbnails.append(small_photo)

    row_width = sum(t.width for t in thumbnails) + gap * (len(thumbnails) - 1)
    width = max(row_width + 2 * margin, 900)

    # Wrap the summary into lines that fit between the margins
    summary_lines = wrap_text(overall_summary, summary_font, max_width=width - 2 * margin)
    words_top = margin + photo_box + 20
    summary_top = words_top + 100
    height = summary_top + len(summary_lines) * summary_line_height + margin

    canvas = Image.new("RGB", (width, height), "#05182d")  # Same dark blue as the app background
    draw = ImageDraw.Draw(canvas)

    # Photos, each centered in its box, with its word underneath
    x = (width - row_width) // 2
    for thumbnail, word in zip(thumbnails, photo_words):
        canvas.paste(thumbnail, (x, margin + (photo_box - thumbnail.height) // 2))
        # The student can edit a word into something long. Shrink the font, step by step, until the word fits
        # in its photo's width plus most of the gap, so it can't run into the next word or off the edge.
        space_for_word = thumbnail.width + gap - 10
        font_size = word_font_size
        word_font = ImageFont.truetype(SUMMARY_IMAGE_WORD_FONT, size=font_size)
        # textlength() measures how wide the text would be, in pixels, in this font
        while draw.textlength(word, font=word_font) > space_for_word and font_size > smallest_word_font_size:
            font_size -= 2
            word_font = ImageFont.truetype(SUMMARY_IMAGE_WORD_FONT, size=font_size)
        # anchor="ma" means the x, y point is the middle-top of the text, which centers it
        draw.text((x + thumbnail.width // 2, words_top), word, font=word_font, fill="white", anchor="ma")
        x += thumbnail.width + gap

    for line_num, line in enumerate(summary_lines):
        draw.text((width // 2, summary_top + line_num * summary_line_height), line, font=summary_font, fill="white", anchor="ma")

    png = io.BytesIO()
    canvas.save(png, format="PNG")
    return png.getvalue()


def wrap_text(text, font, max_width):
    """Split text into lines that are each at most max_width pixels wide in this font. Returns a list of lines.

    Letters have different widths ("i" is narrower than "m"), so we measure each line as it would be drawn,
    rather than counting characters.
    """
    lines = []
    line = ""  # The line being built
    for word in text.split():  # split() also drops line breaks and repeated spaces
        longer_line = f"{line} {word}" if line else word
        # getlength() measures how wide the text would be, in pixels, in this font
        if font.getlength(longer_line) <= max_width:
            line = longer_line
            continue

        # The word doesn't fit, so finish this line and start the next one with the word
        if line:
            lines.append(line)
        # A "word" too long for a whole line (say, 100 letters with no spaces) is cut into pieces that fit
        while font.getlength(word) > max_width:
            letters_that_fit = len(word) - 1
            while letters_that_fit > 1 and font.getlength(word[:letters_that_fit]) > max_width:
                letters_that_fit -= 1
            lines.append(word[:letters_that_fit])
            word = word[letters_that_fit:]
        line = word

    if line:
        lines.append(line)
    return lines
