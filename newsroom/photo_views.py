"""JSON for static/newsroom/js/gu_photos/"""
import functools
import json

from django.http import (
    FileResponse,
    Http404,
    HttpResponseRedirect,
    JsonResponse,
)
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_GET, require_POST

from . import photo_library as library, private_originals
from .models import RedactedPhoto


def staff_json(view):
    """Staff only. Returns errors as JSON instead of redirecting to the login page."""

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_active and request.user.is_staff):
            return JsonResponse(
                {
                    "error": "You have been logged out. Log in again in another tab, "
                    "then try again here."
                },
                status=403,
            )
        try:
            result = view(request, *args, **kwargs)
        except library.LibraryError as e:
            return JsonResponse({"error": str(e)}, status=400)
        return result if isinstance(result, HttpResponseBase) else JsonResponse(result)

    return wrapper


@require_GET
@staff_json
def photo_list(request):
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1
    return library.listing(
        request.GET.get("folder", ""), request.GET.get("q", "")[:200], page
    )


@require_GET
@staff_json
def photo_people(request):
    return {"people": library.photographers()}


@require_GET
@staff_json
def photo_details(request):
    if request.GET.get("src"):
        path = library.photo_for_src(request.GET["src"])
    else:
        path = library.clean_photo(request.GET.get("path"))
    return library.details(path)


@require_GET
@staff_json
def photo_thumbnail(request):
    path = library.clean_photo(request.GET.get("path"))
    response = HttpResponseRedirect(library.thumbnail_url(path))
    patch_cache_control(response, private=True, max_age=60 * 60)
    return response


@require_POST
@staff_json
def photo_upload(request):
    upload = request.FILES.get("photo")
    if upload is None:
        raise library.LibraryError("No photo was received.")
    return library.details(library.add_photo(request.POST.get("folder"), upload))


@require_POST
@staff_json
def photo_folder(request):
    path = library.add_folder(request.POST.get("parent"), request.POST.get("name"))
    return library.describe_folder(path)


@require_GET
@staff_json
def photo_uses(request):
    path = library.clean_photo(request.GET.get("path"))
    uses = private_originals.still_used(
        path, page=request.GET.get("page", ""), src=request.GET.get("src", "")
    )
    return {"uses": uses}


@require_POST
@staff_json
def photo_edit(request):
    path = library.clean_photo(request.POST.get("path"))
    try:
        edits = json.loads(request.POST.get("edits", ""))
    except ValueError as e:
        raise library.LibraryError("These edits are not valid.") from e
    hide_original = request.POST.get("hide_original") != "0"
    return library.details(
        library.edit_photo(path, edits, request.user, hide_original)
    )


@require_GET
@staff_json
def photo_original(request, pk):
    record = get_object_or_404(RedactedPhoto, pk=pk)
    full = private_originals.original_file(record)
    if full is None:
        raise Http404
    response = FileResponse(open(full, "rb"))
    patch_cache_control(response, private=True, no_store=True)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
@staff_json
def photo_use(request):
    wide = request.POST.get("wide") == "1"
    return {
        "srcs": [
            library.article_src(library.clean_photo(path), wide)
            for path in request.POST.getlist("path")
        ]
    }
