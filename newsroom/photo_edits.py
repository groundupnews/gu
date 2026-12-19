"""Edits photos. gu_photos/editor.js repeats these sums for its preview, so
change both together.

The edits are a dict. They are all optional and are done in this order:

    turn    90, 180 or 270, clockwise
    angle   to straighten, degrees clockwise. Zooms in to hide the corners
    areas   [{"kind": "blur" or "cover", "x", "y", "w", "h"}], as fractions of
            the straightened photo
    marks   highlighter lines, [{"points": [[x, y], ...], "size", "color"}].
            size is a fraction of the longest side and color is like "#ffeb3b"
    crop    {"x", "y", "w", "h"}, fractions of the straightened photo
    light   {"brightness", "contrast", "warmth"} from -1 to 1 and
            {"shadows", "sharpness"} from 0 to 1
"""
import math
import random
import re

from PIL import Image, ImageChops, ImageDraw, ImageFilter

MIN_SIDE = 100  # pixels
MAX_ANGLE = 10
MAX_AREAS = 60
MAX_MARKS = 100
MAX_POINTS = 10000  # in one mark
BLUR_BLOCKS = 3  # along the longest side
BLUR_NOISE = 20  # of 255
LIGHT = {
    "brightness": -1,
    "contrast": -1,
    "warmth": -1,
    "shadows": 0,
    "sharpness": 0,
}
TURNS = {
    90: Image.Transpose.ROTATE_270,  # PIL turns anticlockwise
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


class EditError(Exception):
    """The message is shown to the editor."""


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EditError("These edits are not valid.")
    if not math.isfinite(value) or not low <= value <= high:
        raise EditError("These edits are outside the photo.")
    return value


def _box(data):
    if not isinstance(data, dict):
        raise EditError("These edits are not valid.")
    box = {k: _number(data.get(k), 0, 1) for k in ("x", "y", "w", "h")}
    # rounding in the browser can put these just past the edge
    box["w"] = min(box["w"], 1 - box["x"])
    box["h"] = min(box["h"], 1 - box["y"])
    return box


def _clean_mark(data):
    points = data.get("points") if isinstance(data, dict) else None
    if not isinstance(points, list) or not 1 < len(points) <= MAX_POINTS:
        raise EditError("These edits are not valid.")
    if not all(isinstance(point, list) and len(point) == 2 for point in points):
        raise EditError("These edits are not valid.")
    if not re.fullmatch("#[0-9a-f]{6}", str(data.get("color"))):
        raise EditError("These edits are not valid.")
    return {
        # straightening can move the ends past the edge
        "points": [[_number(n, -1, 2) for n in point] for point in points],
        "size": _number(data.get("size"), 0.001, 0.2),
        "color": data["color"],
    }


def clean(data):
    """Check edits from the browser and leave out those that do nothing"""
    if not isinstance(data, dict):
        raise EditError("These edits are not valid.")
    edits = {}
    turn = data.get("turn") or 0
    if turn not in (0, *TURNS):
        raise EditError("These edits are not valid.")
    if turn:
        edits["turn"] = turn
    angle = _number(data.get("angle") or 0, -MAX_ANGLE, MAX_ANGLE)
    if angle:
        edits["angle"] = angle
    areas = data.get("areas") or []
    if not isinstance(areas, list) or len(areas) > MAX_AREAS:
        raise EditError("There are too many blurred and redacted areas.")
    if areas:
        edits["areas"] = []
        for area in areas:
            box = _box(area)
            if area.get("kind") not in ("blur", "cover"):
                raise EditError("These edits are not valid.")
            edits["areas"].append({**box, "kind": area["kind"]})
    marks = data.get("marks") or []
    if not isinstance(marks, list) or len(marks) > MAX_MARKS:
        raise EditError("There are too many highlights.")
    if marks:
        edits["marks"] = [_clean_mark(mark) for mark in marks]
    if data.get("crop"):
        crop = _box(data["crop"])
        if crop["w"] < 0.999 or crop["h"] < 0.999:
            edits["crop"] = crop
    light = data.get("light") or {}
    if not isinstance(light, dict):
        raise EditError("These edits are not valid.")
    light = {k: _number(light.get(k) or 0, low, 1) for k, low in LIGHT.items()}
    if any(light.values()):
        edits["light"] = light
    return edits


def _in_colour(im):
    if im.mode in ("RGB", "RGBA"):
        return im
    if im.mode in ("LA", "PA") or "transparency" in im.info:
        return im.convert("RGBA")
    if im.mode[0] in "IF":
        raise EditError("This kind of image can only be cropped and turned.")
    return im.convert("RGB")


def _mark(im, mark):
    """Draw with a highlighter"""
    longest = max(im.size)
    radius = mark["size"] * longest / 2
    points = [(x * im.width, y * im.height) for x, y in mark["points"]]
    xs, ys = zip(*points)
    left, top = max(0, math.floor(min(xs) - radius)), max(0, math.floor(min(ys) - radius))
    right = min(im.width, math.ceil(max(xs) + radius))
    bottom = min(im.height, math.ceil(max(ys) + radius))
    if right <= left or bottom <= top:
        return
    size = (right - left, bottom - top)
    scale = 3 if max(size) < 1500 else 1  # smooth edges, which only show on small images
    mask = Image.new("L", (size[0] * scale, size[1] * scale))
    draw = ImageDraw.Draw(mask)
    points = [((x - left) * scale, (y - top) * scale) for x, y in points]
    draw.line(points, fill=255, width=max(1, round(radius * 2 * scale)))
    for x, y in points:
        r = radius * scale
        draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    mask = mask.resize(size, Image.Resampling.BOX)
    under = im.crop((left, top, right, bottom))
    plain = under.convert("RGB")
    color = Image.new("RGB", size, mark["color"])
    marked = ImageChops.multiply(plain, color)
    if im.mode == "RGBA":
        alpha = under.getchannel("A")
        marked = Image.composite(marked, color, alpha)
        marked.putalpha(ImageChops.lighter(alpha, mask))
    im.paste(marked, (left, top), mask)


def _hide(im, area):
    """Blur or black out an area. An ordinary blur can be undone by trying every
    number plate until one matches, so this keeps only a few blocks of colour and
    adds noise to them."""
    left, top = math.floor(area["x"] * im.width), math.floor(area["y"] * im.height)
    right = min(im.width, math.ceil((area["x"] + area["w"]) * im.width))
    bottom = min(im.height, math.ceil((area["y"] + area["h"]) * im.height))
    width, height = right - left, bottom - top
    if width < 1 or height < 1:
        return
    if area["kind"] == "cover":
        im.paste((0, 0, 0, 255)[: len(im.getbands())], (left, top, right, bottom))
        return
    block = max(width, height) / BLUR_BLOCKS
    small = (max(1, round(width / block)), max(1, round(height / block)))
    blocks = im.crop((left, top, right, bottom)).resize(small, Image.Resampling.BOX)
    for x in range(small[0]):
        for y in range(small[1]):
            pixel = blocks.getpixel((x, y))
            lighter = random.uniform(-BLUR_NOISE, BLUR_NOISE)
            colour = (c + lighter + random.uniform(-4, 4) for c in pixel[:3])
            colour = tuple(round(min(255, max(0, c))) for c in colour)
            blocks.putpixel((x, y), colour + pixel[3:])  # keeps alpha
    im.paste(blocks.resize((width, height), Image.Resampling.BICUBIC), (left, top))


def _straighten(im, angle):
    a = math.radians(angle)
    sin, cos = math.sin(a), math.cos(a)
    w, h = im.size
    zoom = cos + max(w / h, h / w) * abs(sin)
    x, y = w / 2, h / 2
    # for each new pixel, where it comes from
    a, b, d, e = cos / zoom, sin / zoom, -sin / zoom, cos / zoom
    return im.transform(
        im.size,
        Image.Transform.AFFINE,
        (a, b, x - a * x - b * y, d, e, y - d * x - e * y),
        Image.Resampling.BICUBIC,
    )


def tone_curve(light, channel):
    """What each of the 256 levels becomes"""
    warm = {"R": 1, "G": 0, "B": -1}[channel] * light["warmth"] * 0.15
    curve = []
    for level in range(256):
        v = (level / 255) ** (2 ** -light["brightness"])
        v += light["shadows"] * 1.8 * v * (1 - v) ** 3
        v = (v - 0.5) * (1 + light["contrast"] / 2) + 0.5
        v *= 1 + warm
        curve.append(round(255 * min(1, max(0, v))))
    return curve


def _light(im, light, full_width):
    bands = im.split()
    toned = [
        band.point(tone_curve(light, channel)) for band, channel in zip(bands, "RGB")
    ]
    out = Image.merge("RGB", toned)
    if light["sharpness"]:
        # about one pixel at the size that readers see
        out = out.filter(
            ImageFilter.UnsharpMask(
                radius=full_width / 900,
                percent=round(light["sharpness"] * 120),
                threshold=0,
            )
        )
    if len(bands) == 4:
        out.putalpha(bands[3])
    return out


def apply(im, edits):
    """The edits must come from clean()"""
    if "turn" in edits:
        im = im.transpose(TURNS[edits["turn"]])
    if edits.keys() & {"areas", "marks", "angle", "light"}:
        im = _in_colour(im).copy()
    full_width = im.width
    if "angle" in edits:
        im = _straighten(im, edits["angle"])
    for area in edits.get("areas", []):
        _hide(im, area)
    for mark in edits.get("marks", []):
        _mark(im, mark)
    if "crop" in edits:
        crop = edits["crop"]
        im = im.crop(
            (
                round(crop["x"] * im.width),
                round(crop["y"] * im.height),
                round((crop["x"] + crop["w"]) * im.width),
                round((crop["y"] + crop["h"]) * im.height),
            )
        )
    if min(im.size) < MIN_SIDE:
        raise EditError("That crop is too small to use.")
    if "light" in edits:
        im = _light(im, edits["light"], full_width)
    return im
