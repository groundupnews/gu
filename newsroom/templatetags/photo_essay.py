"""Splits a photo essay body (image paragraph, then <p class="caption">)
into photos. Anything else is kept as-is."""

import re
from urllib.parse import quote, urlparse

from bs4 import BeautifulSoup, NavigableString
from django import template

register = template.Library()

CREDIT_RE = re.compile(r"\s*Photos?(?: by)?:\s*(?P<name>.+?)\.?\s*$")


def _enlarged(url):
    parsed = urlparse(url)
    if not parsed.path.startswith("/media/"):
        return ""
    base = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else ""
    return f"{base}/image/enlarged/?src={quote(parsed.path)}"


def _split_credit(caption):
    """Removes the trailing 'Photo: Name' from a caption and returns the name."""
    strings = [s for s in caption.find_all(string=True) if s.strip()]
    if not strings:
        return ""
    last = strings[-1]
    match = CREDIT_RE.search(last)
    if not match:
        return ""
    last.replace_with(NavigableString(last[: match.start()]))
    return match.group("name").strip()


def _photo_image(tag):
    if tag.name not in ("p", "figure", "div"):
        return None
    img = tag.find("img")
    if img is None or "gu_counter" in img.get("class", []):
        return None
    if tag.get_text(strip=True):
        return None
    return img


@register.filter
def photo_essay(body):
    soup = BeautifulSoup(body or "", "html.parser")
    intro, photos, extras = [], [], []
    nodes = [n for n in soup.contents if not (isinstance(n, NavigableString) and not n.strip())]
    i = 0
    while i < len(nodes):
        node = nodes[i]
        img = _photo_image(node) if node.name else None
        if img is None:
            (extras if photos else intro).append(str(node))
            i += 1
            continue
        link = img.find_parent("a")
        src = img.get("src", "")
        full = link.get("href") if link else src
        caption_html, credit = "", ""
        figcaption = node.find("figcaption")
        nxt = nodes[i + 1] if i + 1 < len(nodes) else None
        if figcaption is not None:
            credit = _split_credit(figcaption)
            caption_html = figcaption.decode_contents().strip()
        elif nxt is not None and nxt.name == "p" and "caption" in nxt.get("class", []):
            credit = _split_credit(nxt)
            caption_html = nxt.decode_contents().strip()
            i += 1
        photos.append(
            {
                "number": len(photos) + 1,
                "src": src,
                "full": full,
                "enlarged": _enlarged(full),
                "alt": img.get("alt", ""),
                "caption": caption_html,
                "credit": credit,
            }
        )
        i += 1

    credits = []
    for p in photos:
        if p["credit"] and p["credit"] not in credits:
            credits.append(p["credit"])

    return {
        "intro": "".join(intro),
        "photos": photos,
        "extras": "".join(extras),
        "photographers": credits,
    }
