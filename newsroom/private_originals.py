"""Moves the originals of redacted photos to where only staff can see them.

They go from MEDIA_ROOT to PRIVATE_MEDIA_ROOT/<RedactedPhoto pk>/<same path> when
the redacted photo is saved in an article or page. Originals that are still used
elsewhere stay, or those pages would break. They are checked again on every save.
"""
import errno
import functools
import html
import logging
import os
import posixpath
import re
import shutil
from urllib.parse import unquote

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.db import models, transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.text import get_text_list
from filebrowser.fields import FileBrowseField
from filebrowser.settings import DIRECTORY, VERSIONS, VERSIONS_BASEDIR

logger = logging.getLogger(__name__)

SIZES = "|".join(sorted(VERSIONS, key=len, reverse=True))
# the names that photo_library.py gives to redacted photos and to other copies
REDACTED_NAME = re.compile(r"photo-[0-9a-f]{12}(?![0-9a-f])")
COPY_SUFFIX = re.compile(r"_(crop|edited)\d*$")

PHOTO_APPS = (
    "newsroom", "flatpages", "agony", "gallery", "socialmedia", "blocks", "letters",
)
NOT_PAGES = {
    "newsroom.ArticleHistory", "newsroom.UserEdit", "newsroom.MostPopular",
    "newsroom.MostDeeplyRead", "newsroom.RedactedPhoto",
}
# rows that no longer show their image
FINISHED = {
    "socialmedia.Tweet": ~models.Q(status="scheduled"),
    "gallery.Duplicate": models.Q(processed=True),
}


class PrivateError(Exception):
    """The message is shown to the editor."""


def private_root():
    media = os.path.realpath(settings.MEDIA_ROOT)
    root = os.path.realpath(
        getattr(settings, "PRIVATE_MEDIA_ROOT", None)
        or os.path.join(os.path.dirname(media), "private_media")
    )
    if os.path.commonpath([root, media]) == media:
        raise PrivateError("PRIVATE_MEDIA_ROOT must not be inside MEDIA_ROOT.")
    return root


def _names(folder):
    try:
        return sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []


def _versions_folder(path):
    """uploads/images/x.jpg has its sizes in _versions/images/"""
    folder = posixpath.dirname(path)
    return posixpath.join(VERSIONS_BASEDIR, folder[len(DIRECTORY) :])


def _files_of(path, root):
    """The photo and its sizes. Old photos have sizes in their own folder too."""
    folder, name = posixpath.split(path)
    stem, ext = posixpath.splitext(name)
    size = re.compile(
        rf"{re.escape(stem)}_(?:{SIZES}){re.escape(ext)}(?:\.jpg)?", re.I
    )
    found = [path] if os.path.isfile(os.path.join(root, path)) else []
    for place in (folder, _versions_folder(path)):
        found += [
            f"{place}/{n}"
            for n in _names(os.path.join(root, place))
            if size.fullmatch(n)
        ]
    return found


def _family(path, root):
    """The photo and its crops and edits, which may show what was hidden."""
    folder, name = posixpath.split(path)
    stem, ext = _base(name)
    copy = re.compile(rf"{re.escape(stem)}(?:_(?:crop|edited)\d*)?{re.escape(ext)}")
    family = {f"{folder}/{n}" for n in _names(os.path.join(root, folder)) if copy.fullmatch(n)}
    return sorted(family | {path})


@functools.lru_cache(maxsize=None)
def _fields_of(model):
    """(text and URL fields, file fields)"""
    if model._meta.app_label not in PHOTO_APPS or model._meta.label in NOT_PAGES:
        return (), ()
    texts, files = [], []
    for field in model._meta.concrete_fields:
        if field.name.startswith("cached_"):
            continue
        if isinstance(field, FileBrowseField):
            files.append(field)
        elif isinstance(field, (models.TextField, models.URLField)):
            texts.append(field)
    return tuple(texts), tuple(files)


def _mentions(path, copies=False):
    """Matches the photo and its sizes in text from _plain(), and with copies also
    its crops."""
    stem, ext = posixpath.splitext(path)
    copy = r"(?:_(?:crop|edited)\d*)?" if copies else ""
    places = f"{re.escape(DIRECTORY)}|{re.escape(VERSIONS_BASEDIR)}/"
    return re.compile(
        rf"(?:{places}){re.escape(stem[len(DIRECTORY):])}"
        rf"{copy}(?:_(?:{SIZES}))?{re.escape(ext)}(?:\.jpg)?(?!\w)",
        re.I,
    )


def _addresses(obj):
    found = []
    try:
        found.append(
            reverse(
                f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change",
                args=[obj.pk],
            )
        )
    except NoReverseMatch:
        pass
    try:
        found.append(obj.get_absolute_url())
    except Exception:
        pass
    if obj._meta.label == "newsroom.Video":
        found.append(reverse("newsroom:video.update", args=[obj.slug]))
    return found


def _plain(value):
    return unquote(html.unescape(value))


def _describe(obj, field):
    name = (getattr(obj, "title", "") or str(obj)).strip() or f"number {obj.pk}"
    if len(name) > 80:
        name = name[:79] + "…"
    what = f"{obj._meta.verbose_name} “{name}”"
    if isinstance(field, FileBrowseField):
        return f"the {str(field.verbose_name).lower()} of {what}"
    return f"the {what}"


def _without(text, src):
    """The text without the image that is being replaced"""
    # links to the full photo are rebuilt on save
    text = re.sub(r"<a\b[^>]*\bbigger-image\b[^>]*>", "", text)
    return text.replace(_plain(src), "", 1)


def _uses(paths, page="", src=""):
    """{path: descriptions of what uses it}, not counting the image with this src
    on the page that is being edited"""
    uses = {path: [] for path in paths}
    mentions = {path: _mentions(path) for path in paths}
    # parts of the address without anything that may be escaped, for a quick query
    bits = {
        path: set(re.findall(r"[A-Za-z0-9]+", posixpath.splitext(path)[0][len(DIRECTORY) :]))
        or {"images"}
        for path in paths
    }
    for model in apps.get_models():
        texts, files = _fields_of(model)
        query = models.Q()
        for field in texts + files:
            for path in paths:
                query |= models.Q(*((f"{field.name}__contains", b) for b in sorted(bits[path])))
        if not query:
            continue
        rows = model._default_manager.filter(query)
        if model._meta.label in FINISHED:
            rows = rows.exclude(FINISHED[model._meta.label])
        for obj in rows.iterator(chunk_size=200):
            here = page and page in _addresses(obj)
            for field in texts + files:
                value = str(getattr(obj, field.name) or "")
                if field in texts:
                    value = _plain(value)
                    if here and src:
                        value = _without(value, src)
                used = [path for path in paths if mentions[path].search(value)]
                if not used:
                    continue
                what = _describe(obj, field)
                if here and field in texts:
                    what = f"this {obj._meta.verbose_name}"
                    if src:
                        what = f"another place in {what}"
                for path in used:
                    if what not in uses[path]:
                        uses[path].append(what)
    return uses


def _all_uses(paths, **kwargs):
    return list(dict.fromkeys(use for uses in _uses(paths, **kwargs).values() for use in uses))


def still_used(path, page="", src=""):
    """What uses the photo, its crops, or the originals it was redacted from"""
    paths = _family(path, settings.MEDIA_ROOT)
    for record in _earlier(path):
        paths += _shown_by(record)
    return _all_uses(paths, page=page, src=src)


def _move(files, source, target):
    """All or nothing"""
    moved = []
    try:
        for name in files:
            old, new = os.path.join(source, name), os.path.join(target, name)
            if os.path.exists(new):
                raise FileExistsError(errno.EEXIST, "Already there", new)
            os.makedirs(os.path.dirname(new), exist_ok=True)
            shutil.move(old, new)
            moved.append((old, new))
    except OSError:
        for old, new in reversed(moved):
            shutil.move(new, old)
        raise


def _folders(record):
    """<pk>, and <pk>-2 etc. if a file with the same name was already there"""
    folder = os.path.join(private_root(), str(record.pk))
    found = []
    while os.path.isdir(folder):
        found.append(folder)
        folder = os.path.join(private_root(), f"{record.pk}-{len(found) + 1}")
    return found


def _new_folder(record, files):
    folders = _folders(record)
    for folder in folders:
        if not any(os.path.exists(os.path.join(folder, name)) for name in files):
            return folder
    number = f"-{len(folders) + 1}" if folders else ""
    return os.path.join(private_root(), f"{record.pk}{number}")


def _base(path):
    """(stem, extension) without _crop or _edited"""
    stem, ext = posixpath.splitext(path)
    return COPY_SUFFIX.sub("", stem), ext


def _same_photo(record):
    """All redactions of this photo, this one first. The private files are in the
    folder of whichever moved them."""
    base = _base(record.original)
    others = type(record).objects.filter(original__startswith=base[0])
    others = others.exclude(pk=record.pk).order_by("-pk")
    return [record] + [r for r in others if _base(r.original) == base]


def _update(record, records=None, **values):
    records = records or _same_photo(record)
    type(record).objects.filter(pk__in=[r.pk for r in records]).update(
        modified=timezone.now(), **values
    )
    for name, value in values.items():
        setattr(record, name, value)


def _earlier(path):
    """The records of earlier redactions that this photo was made from"""
    from .models import RedactedPhoto

    found = []
    while True:
        record = RedactedPhoto.objects.filter(redacted="".join(_base(path))).first()
        if record is None or record in found:
            return found
        found.append(record)
        path = record.original


def _shown_by(record):
    """Public files that show what was hidden"""
    family = _family(record.original, settings.MEDIA_ROOT)
    return [path for path in family if path != record.redacted]


def make_private(records):
    """Move the originals that aren't used. Returns the records that are done."""
    from . import photo_library

    every = {r.pk: r for record in records for r in [record, *_earlier(record.original)]}
    todo = [record for record in every.values() if not record.made_private]
    shown = {record.pk: _shown_by(record) for record in todo}
    uses = _uses(sorted({path for paths in shown.values() for path in paths}))
    done = []
    for record in todo:
        _update(record, hide_original=True)
        if not record.saved:
            record.saved = True
            record.save(update_fields=["saved", "modified"])
        unused = [path for path in shown[record.pk] if not uses[path]]
        try:
            _hide_files(record, unused)
        except (OSError, PrivateError):
            logger.exception("Could not make %s private", record.original)
            continue
        if len(unused) == len(shown[record.pk]):
            _update(record, made_private=timezone.now())
            done.append(record)
    photo_library.forget_index()
    return done


def _hide_files(record, paths):
    root = settings.MEDIA_ROOT
    # twice, in case another size was generated in the meantime
    for _ in range(2):
        files = [name for path in paths for name in _files_of(path, root)]
        if not files:
            return
        folder = _new_folder(record, files)
        os.makedirs(private_root(), mode=0o700, exist_ok=True)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        _move(files, root, folder)


def _files_in(folder):
    return [
        os.path.relpath(os.path.join(where, name), folder)
        for where, _, names in os.walk(folder)
        for name in names
    ]


def make_public(record):
    from . import photo_library

    root = settings.MEDIA_ROOT
    records = _same_photo(record)
    found = {folder: _files_in(folder) for r in records for folder in _folders(r)}
    names = [name for files in found.values() for name in files]
    if len(names) > len(set(names)):
        # different photos with the same name, so only restore this one
        records = [record]
        found = {folder: _files_in(folder) for folder in _folders(record)}
        names = [name for files in found.values() for name in files]
    if not names:
        raise PrivateError("There is nothing to put back.")
    if len(names) > len(set(names)) or any(
        os.path.exists(os.path.join(root, name)) for name in names
    ):
        raise PrivateError("There is another photo with that name in the library now.")
    for folder, files in found.items():
        _move(files, folder, root)
        shutil.rmtree(folder, ignore_errors=True)
    photo_library.forget_index()
    _update(record, records, made_private=None, hide_original=False)


def original_file(record, public=True):
    folders = [folder for r in _same_photo(record) for folder in _folders(r)]
    for folder in folders + [settings.MEDIA_ROOT] * public:
        full = os.path.join(folder, record.original)
        if os.path.isfile(full):
            return full
    return None


def original_url(path):
    """Staff-only link to the photo from before any redactions, or an empty string"""
    if not REDACTED_NAME.search(path):
        return ""
    records = _earlier(path)
    if not records or original_file(records[-1]) is None:
        return ""
    return reverse("newsroom:photos.original", args=[records[-1].pk])


def holds(path):
    """Whether a private photo has this name. If a new photo got it, the private one
    couldn't be put back and old pages would show the wrong photo."""
    from .models import RedactedPhoto

    base = _base(path)
    return any(
        os.path.exists(os.path.join(folder, path))
        for record in RedactedPhoto.objects.filter(original__startswith=base[0])
        for folder in _folders(record)
    )


def status(record):
    """(state, what still uses it)"""
    if record.made_private:
        return "private", []
    if not record.hide_original:
        return "public", []
    uses = _all_uses(_shown_by(record))
    if not uses:
        return "failed", []
    return ("copy" if original_file(record, public=False) else "used"), uses


def _text_of(instance):
    texts, files = _fields_of(type(instance))
    # __dict__ skips deferred fields
    values = (instance.__dict__.get(field.attname) for field in texts + files)
    return _plain(" ".join(str(value) for value in values if value))


def _redacted_in(text):
    from .models import RedactedPhoto

    names = set(REDACTED_NAME.findall(text))
    query = models.Q()
    for name in names:
        query |= models.Q(redacted__contains=f"/{name}")
    return RedactedPhoto.objects.filter(query) if names else RedactedPhoto.objects.none()


def after_change(instance):
    if instance._meta.apps is not apps:
        return  # in a migration
    if any(_fields_of(type(instance))):
        # robust, so that errors here don't break saving. Django can't log errors in a
        # functools.partial
        transaction.on_commit(lambda: _changed(instance), robust=True)


def _changed(instance):
    from .models import RedactedPhoto

    _redacted_in(_text_of(instance)).filter(saved=False).update(
        saved=True, modified=timezone.now()
    )
    waiting = RedactedPhoto.objects.filter(
        saved=True, hide_original=True, made_private=None
    )
    done = make_private(waiting) if waiting else []
    instance.originals_hidden = getattr(instance, "originals_hidden", []) + done


def tell_editor(request, instance):
    """Tell them what happened to the originals. Call this after saving."""
    transaction.on_commit(lambda: _tell(request, instance), robust=True)


def _tell(request, instance):
    from .models import RedactedPhoto

    def name(path):
        return posixpath.basename(path)

    for record in getattr(instance, "originals_hidden", []):
        messages.info(
            request, f"The original of {name(record.redacted)} is now staff only."
        )
    text = _text_of(instance)
    here = [r for found in _redacted_in(text) for r in [found, *_earlier(found.original)]]
    for record in {r.pk: r for r in here if r.hide_original}.values():
        state, uses = status(record)
        redacted = name(record.redacted)
        if state == "failed":
            messages.error(
                request,
                f"The original of {redacted} is still public because it could not be "
                "moved. Please report this.",
            )
        elif state in ("used", "copy"):
            what = "A copy of the original" if state == "copy" else "The original"
            messages.warning(
                request,
                f"{what} of {redacted} is still public because it is used in "
                f"{get_text_list(uses, 'and')}. Replace it there too.",
            )
    for record in RedactedPhoto.objects.exclude(made_private=None):
        if _mentions(record.original).search(text) and not os.path.exists(
            os.path.join(settings.MEDIA_ROOT, record.original)
        ):
            messages.warning(
                request,
                f"{name(record.original)} won't show here because it is staff only. "
                f"Use {name(record.redacted)} instead.",
            )


def brings_back(old, new):
    """The name of a photo in the old text that was redacted since, or None"""
    from .models import RedactedPhoto

    old, new = _plain(str(old or "")), _plain(str(new or ""))
    redacted_here = set(_redacted_in(new).values_list("pk", flat=True))
    for record in RedactedPhoto.objects.filter(saved=True):
        shown = _mentions("".join(_base(record.original)), copies=True)
        if (
            (record.made_private or record.pk in redacted_here)
            and shown.search(old)
            and not shown.search(new)
        ):
            return posixpath.basename(record.original)
    return None
