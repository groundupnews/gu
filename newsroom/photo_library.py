"""The photo library behind the "Add photos" button in the article editors.

Uses the same files as filebrowser. Paths are relative to MEDIA_ROOT, e.g.
uploads/images/photographers/Ashraf Hendricks/betway-1079.jpg
"""
import io
import logging
import os
import posixpath
import re
import secrets
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from filebrowser.base import FileObject
from filebrowser.settings import MAX_UPLOAD_SIZE, VERSIONS
from filebrowser.utils import convert_filename
from PIL import Image, ImageOps, IptcImagePlugin

from . import photo_edits, private_originals
from .models import Author, RedactedPhoto

logger = logging.getLogger(__name__)

ROOT = "uploads/images"
PHOTOGRAPHERS = ROOT + "/photographers"
PER_PAGE = 60
MAX_FOLDER_MATCHES = 24
EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")
UPLOAD_FORMATS = {
    "JPEG": (".jpg", ".jpeg"),
    "PNG": (".png",),
    "GIF": (".gif",),
    "WEBP": (".webp",),
}
THUMB_VERSION = "medium"
NORMAL_VERSION = "extra_large"
WIDE_VERSION = "huge"  # for full width articles
SAVE_QUALITY = 95

INDEX_KEY = "photo_library_index"
INDEX_SECONDS = 10 * 60

VERSION_NAME = re.compile(
    r"^(?P<root>.+?)_(?:%s)(?P<ext>\.\w+)$" % "|".join(VERSIONS), re.I
)
# default captions from cameras
CAMERA_CAPTION = re.compile(r"digital camera|^sony dsc$|^default$|^dcim", re.I)
ORIENTATION_TAG = 0x0112
GPS_TAG = 0x8825
DESCRIPTION_TAG = 0x010E
ARTIST_TAG = 0x013B
COPYRIGHT_TAG = 0x8298


class LibraryError(Exception):
    """The message is shown to the editor."""


def clean_path(path):
    path = posixpath.normpath((path or ROOT).replace("\\", "/").strip("/"))
    if "\0" in path or (path != ROOT and not path.startswith(ROOT + "/")):
        raise LibraryError("That is not in the photo library.")
    if any(part.startswith(".") for part in path.split("/")):
        raise LibraryError("That is not in the photo library.")
    return path


def clean_photo(path):
    path = clean_path(path)
    if not path.lower().endswith(EXTENSIONS) or not default_storage.exists(path):
        raise LibraryError("That photo could not be found.")
    return path


def clean_folder(path):
    path = clean_path(path)
    if not os.path.isdir(default_storage.path(path)):
        raise LibraryError("That folder could not be found.")
    return path


def photo_for_src(src):
    """Path of the original photo for the src of an <img> in an article."""
    path = unquote(urlparse(src).path)
    if not path.startswith(settings.MEDIA_URL):
        raise LibraryError("This image is not in the photo library.")
    path = path[len(settings.MEDIA_URL) :]
    if ".." in path.split("/"):
        raise LibraryError("This image is not in the photo library.")
    return clean_photo(FileObject(path).original.path)


def _is_photo(name):
    return name.lower().endswith(EXTENSIONS) and not name.startswith(".")


def _without_versions(names):
    """Old uploads have photo_large.jpg etc. next to photo.jpg."""
    present = set(names)
    for name in names:
        match = VERSION_NAME.match(name)
        if not match or match["root"] + match["ext"] not in present:
            yield name


def _scan(folder):
    """Folders by name and photos newest first, as (mtime, path)."""
    folders, found = [], {}
    with os.scandir(default_storage.path(folder)) as entries:
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    folders.append(f"{folder}/{entry.name}")
                elif _is_photo(entry.name):
                    found[entry.name] = entry.stat().st_mtime
            except OSError:
                continue  # just deleted
    photos = [(found[n], f"{folder}/{n}") for n in _without_versions(list(found))]
    photos.sort(reverse=True)
    folders.sort(key=str.lower)
    return folders, photos


def _index():
    """Every folder and photo. Cached, because walking the library is slow."""
    index = cache.get(INDEX_KEY)
    if index is None:
        folders, photos, todo = [], [], [ROOT]
        while todo:
            try:
                inside, here = _scan(todo.pop())
            except OSError:
                continue
            folders += inside
            photos += here
            todo += inside
        folders.sort(key=str.lower)
        photos.sort(reverse=True)
        index = (folders, photos)
        cache.set(INDEX_KEY, index, INDEX_SECONDS)
    return index


def forget_index():
    cache.delete(INDEX_KEY)


def _words(text):
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def credit_for(path):
    """Photographer's name, from photographers/<name>/ in the path."""
    parts = path.split("/")
    if len(parts) < 5 or parts[2] != "photographers":
        return ""
    name = parts[3].replace("_", " ").strip()
    if name == name.lower():
        name = re.sub(r"(^|[\s-])(\w)", lambda m: m[1] + m[2].upper(), name)
    return name


def photographers():
    """People with a folder, newest photo first, then authors without one"""
    folders, photos = _index()
    counts = {f: 0 for f in folders if posixpath.dirname(f) == PHOTOGRAPHERS}
    newest = []
    for _, path in photos:
        if path.startswith(PHOTOGRAPHERS + "/"):
            folder = "/".join(path.split("/")[:4])
            if folder in counts:
                if not counts[folder]:
                    newest.append(folder)
                counts[folder] += 1
    newest += [f for f in counts if not counts[f]]
    people = [
        {"name": credit_for(f + "/x"), "path": f, "photos": counts[f]} for f in newest
    ]
    known = {_words(person["name"]) for person in people}
    for names in Author.objects.order_by("first_names", "last_name").values_list(
        "first_names", "last_name"
    ):
        name = " ".join(" ".join(names).split())
        if name and _words(name) not in known:
            known.add(_words(name))
            people.append({"name": name, "path": "", "photos": 0})
    return people


def describe_folder(path):
    return {
        "path": path,
        "name": posixpath.basename(path),
        "parent": posixpath.basename(posixpath.dirname(path)),
    }


def describe_photo(path):
    return {
        "path": path,
        "name": posixpath.basename(path),
        "folder": posixpath.dirname(path),
        "url": default_storage.url(path),
        "credit": credit_for(path),
        "original_url": private_originals.original_url(path),
    }


def listing(folder="", query="", page=1):
    """Search results, a folder, or else the latest photos"""
    query = _words(query)
    if query:
        terms = query.split()
        all_folders, all_photos = _index()

        def matches(text):
            text = _words(text[len(ROOT) :])
            return all(term in text for term in terms)

        folders = [
            f for f in all_folders if all(t in _words(posixpath.basename(f)) for t in terms)
        ][:MAX_FOLDER_MATCHES]
        photos = [p for p in all_photos if matches(p[1])]
    elif folder:
        folder = clean_folder(folder)
        folders, photos = _scan(folder)
    else:
        folders, photos = [], _index()[1]
    start = (page - 1) * PER_PAGE
    return {
        "folders": [describe_folder(f) for f in folders] if page == 1 else [],
        "photos": [describe_photo(p) for _, p in photos[start : start + PER_PAGE]],
        "total": len(photos),
        "more": len(photos) > start + PER_PAGE,
        "max_upload": MAX_UPLOAD_SIZE,
    }


def photographers_caption(im):
    """The caption saved in the file"""
    caption = ""
    try:
        iptc = IptcImagePlugin.getiptcinfo(im) or {}
        value = iptc.get((2, 120)) or b""
        if isinstance(value, list):
            value = value[0]
        try:
            caption = value.decode("utf-8")
        except UnicodeDecodeError:
            caption = value.decode("latin-1")
        if not caption.strip():
            caption = str(im.getexif().get(DESCRIPTION_TAG) or "")
    except Exception:  # broken metadata shouldn't stop anyone using a photo
        logger.warning("Could not read caption in %s", im, exc_info=True)
    caption = " ".join(caption.replace("\0", " ").split())
    return "" if CAMERA_CAPTION.search(caption) else caption[:1000]


def moves(im):
    # MPO is a JPEG with a second picture in it, which many phones make
    return im.format != "MPO" and getattr(im, "is_animated", False)


def details(path):
    photo = describe_photo(path)
    photo.update(width=0, height=0, suggested_caption="", can_edit=False)
    photo["warning"] = "SVG images can’t be edited here."
    if not path.lower().endswith(".svg"):
        try:
            with default_storage.open(path) as f, Image.open(f) as im:
                photo["width"], photo["height"] = im.size
                photo["can_edit"] = not moves(im)
                photo["warning"] = (
                    "" if photo["can_edit"] else "Animated images can’t be edited here."
                )
                photo["suggested_caption"] = photographers_caption(im)
        except (OSError, SyntaxError, Image.DecompressionBombError) as e:
            raise LibraryError("That file is not a readable image.") from e
    return photo


def article_src(path, wide=False):
    """URL of the right sized copy to put in an article."""
    if path.lower().endswith(".svg"):
        return default_storage.url(path)
    try:
        if path.lower().endswith((".gif", ".webp")):
            with default_storage.open(path) as f, Image.open(f) as im:
                if moves(im):
                    return default_storage.url(path)  # resizing loses the animation
        version = FileObject(path).version_generate(
            WIDE_VERSION if wide else NORMAL_VERSION
        )
        return version.url
    except Exception as e:
        logger.exception("Could not make article version of %s", path)
        raise LibraryError(
            f"{posixpath.basename(path)} could not be resized. Is it a real image?"
        ) from e


def thumbnail_url(path):
    if not path.lower().endswith(".svg"):
        try:
            return FileObject(path).version_generate(THUMB_VERSION).url
        except Exception:
            logger.warning("Could not make thumbnail of %s", path, exc_info=True)
    return default_storage.url(path)


def _encode(im, fmt, source, keep_words=True):
    out = io.BytesIO()
    options = {}
    # a CMYK or grey profile is wrong once converted to RGB
    same_colours = all((im.mode == m) == (source.mode == m) for m in ("CMYK", "L"))
    if source.info.get("icc_profile") and same_colours:
        options["icc_profile"] = source.info["icc_profile"]
    if fmt in ("JPEG", "WEBP"):
        options["quality"] = SAVE_QUALITY
    if fmt in ("JPEG", "WEBP") and keep_words:
        # not the rest, which may say where the photo was taken
        old, kept = source.getexif(), Image.Exif()
        for tag in (DESCRIPTION_TAG, ARTIST_TAG, COPYRIGHT_TAG):
            if old.get(tag):
                kept[tag] = old[tag]
        options["exif"] = kept.tobytes()
    if fmt == "JPEG" and im.mode not in ("L", "RGB", "CMYK"):
        im = im.convert("RGB")
    # Pillow would copy comments etc. to the new file
    im.info = {k: v for k, v in im.info.items() if k == "transparency"}
    im.save(out, fmt, **options)
    return out.getvalue()


def _without_place(im, data):
    """Remove the GPS position from a JPEG without compressing it again"""
    old, exif = im.info.get("exif", b""), im.getexif()
    if im.format not in ("JPEG", "MPO") or GPS_TAG not in exif:
        return data
    del exif[GPS_TAG]

    def segment(content):
        return b"\xff\xe1" + (len(content) + 2).to_bytes(2, "big") + content

    if segment(old) not in data:
        logger.warning("Could not remove the GPS position from a photo")
        return data
    return data.replace(segment(old), segment(exif.tobytes()), 1)


def _save(path, data):
    root, ext = os.path.splitext(path)
    while private_originals.holds(path):
        path = default_storage.get_alternative_name(root, ext)
    path = default_storage.save(path, ContentFile(data))
    forget_index()
    return path


def add_photo(folder, upload):
    folder = clean_folder(folder)
    limit = f"{MAX_UPLOAD_SIZE // (1024 * 1024)} MB"
    if upload.size > MAX_UPLOAD_SIZE:
        raise LibraryError(f"This photo is larger than {limit}. Please make it smaller.")
    data = upload.read()
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = "JPEG" if im.format == "MPO" else im.format
            if fmt not in UPLOAD_FORMATS:
                raise LibraryError("Please use a JPEG, PNG, GIF or WebP image.")
            im.load()
            # The resized copies lose the orientation tag, so turn the photo now
            if im.getexif().get(ORIENTATION_TAG, 1) != 1:
                data = _encode(ImageOps.exif_transpose(im), fmt, im)
            else:
                data = _without_place(im, data)
    except (OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise LibraryError("Please use a JPEG, PNG, GIF or WebP image.") from e
    root, ext = os.path.splitext(convert_filename(os.path.basename(upload.name)))
    if ext.lower() not in UPLOAD_FORMATS[fmt]:
        ext = UPLOAD_FORMATS[fmt][0]
    root = root.strip("._- ") or "photo"
    # march_large.jpg would look like the large version of march.jpg
    version = VERSION_NAME.match(root + ext)
    if version:
        root = f"{version['root']}-{root[len(version['root']) + 1 :]}"
    return _save(f"{folder}/{root}{ext}", data)


def add_folder(parent, name):
    parent = clean_folder(parent)
    # allows names like J.P. O'Brien
    name = " ".join(re.sub(r"[^\w\s.'\u2019-]", "", name or "").split())[:80].strip(". ")
    if not name:
        raise LibraryError("Please give the folder a name.")
    path = clean_path(f"{parent}/{name}")
    try:
        os.mkdir(default_storage.path(path))
    except FileExistsError as e:
        raise LibraryError("There is already a folder with that name.") from e
    except OSError as e:
        logger.exception("Could not make folder %s", path)
        raise LibraryError("The folder could not be made.") from e
    forget_index()
    return path


def edit_photo(path, edits, user=None, hide_original=True):
    """Save an edited copy next to the original. See photo_edits.py for the edits."""
    try:
        edits = photo_edits.clean(edits)
        if not edits:
            raise LibraryError("Nothing was changed.")
        with default_storage.open(path) as f, Image.open(f) as im:
            if moves(im):
                raise LibraryError("Animated images can’t be edited here.")
            fmt = "JPEG" if im.format == "MPO" else im.format
            hides = "areas" in edits
            edited = photo_edits.apply(im, edits)
            data = _encode(edited, fmt, im, keep_words=not hides)
    except photo_edits.EditError as e:
        raise LibraryError(str(e)) from e
    except (OSError, SyntaxError, KeyError, ValueError, Image.DecompressionBombError) as e:
        logger.exception("Could not edit %s", path)
        raise LibraryError("That photo could not be edited.") from e
    root, ext = posixpath.splitext(path)
    if hides:
        # The original may still be public, so its name must not give it away
        root = f"{posixpath.dirname(path)}/photo-{secrets.token_hex(6)}"
    else:
        name = "crop" if set(edits) == {"crop"} else "edited"
        root = private_originals.COPY_SUFFIX.sub("", root) + f"_{name}"
        # not Django's random suffix, which private_originals.py wouldn't recognise
        plain, number = root, 1
        while default_storage.exists(root + ext) or private_originals.holds(root + ext):
            number += 1
            root = f"{plain}{number}"
    new_path = _save(root + ext, data)
    if hides:
        RedactedPhoto.objects.create(
            redacted=new_path, original=path, user=user, hide_original=hide_original
        )
    return new_path
