import base64
import io

import mss
from PIL import Image


def capture_screen_base64(max_width: int = 1280, quality: int = 72) -> dict:
    with mss.mss() as sct:
        monitor = sct.monitors[1]
        raw = sct.grab(monitor)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    orig_w, orig_h = img.size
    if orig_w > max_width:
        ratio = max_width / float(orig_w)
        img = img.resize((max_width, int(orig_h * ratio)), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    encoded = base64.b64encode(buf.getvalue()).decode("utf-8")

    return {
        "image_base64": encoded,
        "width": img.size[0],
        "height": img.size[1],
        "scale_x": orig_w / img.size[0],
        "scale_y": orig_h / img.size[1],
    }
