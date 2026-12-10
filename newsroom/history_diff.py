"""Diffs of ArticleHistory values for the admin detail page.

Text is compared as escaped source (HTML tags are shown, not rendered).
Removed text is wrapped in <del> and added text in <ins>.
"""

import datetime
import difflib
import re

from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

LABELS = {
    "title": "Title",
    "subtitle": "Subtitle",
    "body": "Body",
    "cached_byline": "Byline",
    "published": "Publish time",
    "category": "Category",
    "region": "Region",
    "main_topic": "Main topic",
    "stickiness": "Stickiness",
}

INLINE_TEXT_FIELDS = ("title", "subtitle", "cached_byline")

# Tags, runs of whitespace, and runs of other text: a tag is one token so
# a changed attribute marks the whole tag.
TOKEN_REGEX = re.compile(r"<[^>]*>|\s+|[^\s<]+")

# Where the body is split into paragraphs: line breaks, and after closing
# block tags in case the HTML has several blocks on one line.
BLOCK_END_REGEX = re.compile(
    r"\n|(?<=</p>)|(?<=</h[1-6]>)|(?<=</li>)|(?<=</ul>)|(?<=</ol>)"
    r"|(?<=</blockquote>)|(?<=</figure>)|(?<=</div>)|(?<=</table>)",
    re.IGNORECASE,
)

# The tracking pixel Article.insert_pixel adds: long and of no interest.
PIXEL_REGEX = re.compile(
    r"<img[^>]*(?:class=\"[^\"]*gu_counter|id=\"gu_counter)[^>]*>", re.IGNORECASE
)
PIXEL_TEXT = "[tracking pixel]"

# Unchanged paragraphs shown either side of a change.
CONTEXT_BLOCKS = 1


def label(field):
    return LABELS.get(field, field)


def inline_diff(old, new):
    """Word-level diff of two strings as safe HTML. Changes separated only
    by whitespace are joined, so a rewritten phrase shows as one deletion
    followed by one insertion rather than alternating words.
    """
    old_tokens = TOKEN_REGEX.findall(old or "")
    new_tokens = TOKEN_REGEX.findall(new or "")
    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    opcodes = matcher.get_opcodes()
    # Each segment: [changed?, old text, new text]
    segments = []
    for index, (op, i1, i2, j1, j2) in enumerate(opcodes):
        removed = "".join(old_tokens[i1:i2])
        added = "".join(new_tokens[j1:j2])
        changed = op != "equal"
        if (
            not changed
            and not added.strip()
            and 0 < index < len(opcodes) - 1
        ):
            changed = True  # whitespace between two changes
        if segments and changed and segments[-1][0]:
            segments[-1][1] += removed
            segments[-1][2] += added
        else:
            segments.append([changed, removed, added])
    parts = []
    for changed, removed, added in segments:
        if not changed:
            parts.append(escape(added))
            continue
        if removed:
            parts.append(f"<del>{escape(removed)}</del>")
        if added:
            parts.append(f"<ins>{escape(added)}</ins>")
    return mark_safe("".join(parts))


def split_blocks(text):
    return [block for block in BLOCK_END_REGEX.split(text or "") if block.strip()]


def block_diff(old, new):
    """Paragraph-level diff of two bodies: a list of rows, each a dict with
    kind "same" (html), "changed" (html) or "skipped" (count of unchanged
    paragraphs not shown).
    """
    old_blocks = split_blocks(old)
    new_blocks = split_blocks(new)
    matcher = difflib.SequenceMatcher(None, old_blocks, new_blocks, autojunk=False)
    opcodes = matcher.get_opcodes()
    rows = []
    for index, (op, i1, i2, j1, j2) in enumerate(opcodes):
        if op != "equal":
            rows.append(
                {
                    "kind": "changed",
                    "html": inline_diff(
                        "\n".join(old_blocks[i1:i2]), "\n".join(new_blocks[j1:j2])
                    ),
                }
            )
            continue
        same = [{"kind": "same", "html": escape(b)} for b in new_blocks[j1:j2]]
        # Context after the previous change and before the next one.
        lead = CONTEXT_BLOCKS if index > 0 else 0
        trail = CONTEXT_BLOCKS if index < len(opcodes) - 1 else 0
        if len(same) <= lead + trail + 1:
            rows += same
            continue
        rows += same[:lead]
        rows.append({"kind": "skipped", "count": len(same) - lead - trail})
        if trail:
            rows += same[-trail:]
    return rows


def format_value(field, value):
    """A recorded value as plain display text."""
    if value is None or value == "":
        return None
    if field == "published":
        when = timezone.localtime(datetime.datetime.fromisoformat(value))
        return when.strftime("%-d %B %Y, %H:%M")
    if isinstance(value, dict):
        return value.get("name")
    return str(value)


def field_section(field, found, previous, current):
    """What the detail page shows for one changed field: a dict with the
    field's label and the kind of display ("initial", "inline", "body" or
    "values") with what it needs.
    """
    section = {"field": field, "label": label(field)}
    if field == "body":
        current = PIXEL_REGEX.sub(PIXEL_TEXT, current or "")
        previous = PIXEL_REGEX.sub(PIXEL_TEXT, previous or "")
    if not found:
        section["kind"] = "initial"
        section["value"] = format_value(field, current)
        section["long"] = field == "body"
    elif field == "body":
        section["kind"] = "body"
        section["rows"] = block_diff(previous, current)
    elif field in INLINE_TEXT_FIELDS:
        section["kind"] = "inline"
        section["html"] = inline_diff(previous, current)
    else:
        section["kind"] = "values"
        section["before"] = format_value(field, previous)
        section["after"] = format_value(field, current)
    return section

