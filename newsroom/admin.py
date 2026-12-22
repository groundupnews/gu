import logging
import re

from django import forms
from django.contrib import admin, messages
from django.contrib.flatpages.admin import FlatPageAdmin
from django.contrib.flatpages.models import FlatPage
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.utils.text import get_text_list
from django.utils.translation import gettext_lazy as _
from django.db.models import Count, Sum
from django.db.models import F
from django.utils.html import format_html, mark_safe
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse

from filebrowser.settings import ADMIN_VERSIONS, VERSIONS
from letters.admin import LetterInline
from payment.admin import CommissionInline, InvoiceInline
from payment.models import Commission
from republisher.admin import RepublisherInline
from socialmedia.admin import TweetInline
from socialmedia.common import SCHEDULE_RESULTS

from . import history_diff, models, private_originals, utils
from .forms import VideoRolesField

logger = logging.getLogger(__name__)

# Used to select sizes of images
IMAGE_SIZE_CHOICES = [
    (
        item,
        VERSIONS[item]["verbose_name"],
    )
    for item in ADMIN_VERSIONS
]
IMAGE_SIZE_CHOICES.append(
    (
        "LEAVE",
        "LEAVE",
    )
)


# Regular expression to replace TinyMCE's pesky insertion of width
# and height attributes into images.

blankpara_regex = re.compile(r"<p[^>]*?>\s*?</p>|<p[^>]*?>\s*?&nbsp;\s*?</p>")

img_regex = re.compile(r'(<img(.*?))(height="(.*?)")(.*?)(width="(.*?)")(.*?)(>)')

figure_regex = re.compile(
    r'(<p>)(.*?)(<img)(.*?)(/>)(.*?)(</p>)(.*?)\r\n(<p) (class="caption")(.*?)>(.*?)(</p>)'
)


class CorrectionInline(admin.StackedInline):
    model = models.Correction
    extra = 0


class ArticleForm(forms.ModelForm):
    summary_image_size = forms.ChoiceField(choices=IMAGE_SIZE_CHOICES, initial="medium")
    # primary_image_size = forms.ChoiceField(choices=IMAGE_SIZE_CHOICES,
    #                                       initial="extra_large")

    """Remove height and width from TinyMCE image insertions.
    """

    def clean_main_topic(self):
        if self.cleaned_data["main_topic"] == "(None)":
            self.cleaned_data["main_topic"] = None
        return self.cleaned_data["main_topic"]

    def clean(self, *args, **kwargs):
        if self.instance.pk:
            if self.instance.version > self.cleaned_data["version"]:
                raise ValidationError(utils.get_edit_lock_msg(self.instance.user))

        if self.cleaned_data["main_topic"]:
            self.cleaned_data["topics"] = self.cleaned_data[
                "topics"
            ] | models.Topic.objects.filter(name=self.cleaned_data["main_topic"])

        # Transform the body to fix Wysiwyg editor limitations

        if self.cleaned_data["use_editor"]:
            body = self.cleaned_data["body"]
            self.cleaned_data["body"] = utils.replaceBadHtmlWithGood(body)

        super(ArticleForm, self).clean(*args, **kwargs)


class ArticleAdmin(admin.ModelAdmin):
    form = ArticleForm
    list_display = (
        "pk",
        "new_edit",
        "old_edit",
        "created",
        "modified",
        "published",
        "is_published",
        "cached_byline_no_links",
        "category",
    )
    prepopulated_fields = {"slug": ("title",)}
    search_fields = [
        "title",
        "cached_byline_no_links",
    ]
    date_hierarchy = "modified"
    ordering = [
        "-modified",
    ]
    list_filter = ["published", "category", "region", "topics"]
    raw_id_fields = (
        "author_01",
        "author_02",
        "author_03",
        "author_04",
        "author_05",
        "topics",
        "main_topic",
    )
    autocomplete_lookup_fields = {
        "fk": [
            "author_01",
            "author_02",
            "author_03",
            "author_04",
            "author_05",
            "main_topic",
        ],
        "m2m": [
            "topics",
        ],
    }

    readonly_fields = (
        "cached_byline_no_links",
        "cached_summary_text",
        "user",
        "modified",
    )

    fieldsets = (
        (
            "Identifying Information",
            {
                "classes": ("wide",),
                "fields": (
                    "title",
                    "subtitle",
                    "cached_byline_no_links",
                    "author_01",
                ),
            },
        ),
        (
            "Additional authors",
            {
                "classes": ("wide grp-collapse grp-closed",),
                "fields": (
                    "author_02",
                    "author_03",
                    "author_04",
                    "author_05",
                    (
                        "byline",
                        "byline_style",
                    ),
                    "editor_feedback",
                ),
            },
        ),
        ("Content", {"classes": ("wide",), "fields": ("body",)}),
        (
            "Publish",
            {
                "fields": (
                    "category",
                    "topics",
                    "main_topic",
                    "region",
                    (
                        "recommended",
                        "undistracted_layout",
                    ),
                    "slug",
                    "published",
                ),
            },
        ),
        (
            "Summary Image and text",
            {
                "classes": ("grp-collapse grp-closed",),
                "fields": (
                    "summary_image",
                    "summary_image_size",
                    "summary_image_alt",
                    "cached_summary_text",
                    "summary_text",
                    "summary_template",
                ),
            },
        ),
        (
            "Advanced",
            {
                "classes": ("grp-collapse grp-closed",),
                "fields": (
                    "copyright",
                    "include_in_rss",
                    (
                        "letters_on",
                        "comments_on",
                        "collapse_comments",
                    ),
                    "stickiness",
                    "exclude_from_list_views",
                    "use_editor",
                    (
                        "template",
                        "template_process",
                    ),
                    "additional_head_scripts",
                    "additional_body_scripts",
                    "activate_slideshow",
                    (
                        "last_tweeted",
                        "notified_authors",
                    ),
                    (
                        "author_payment",
                        "override_commissions_system",
                        "commissions_processed",
                    ),
                    (
                        "suppress_ads",
                        "promote_article",
                        "encourage_republish",
                    ),
                    ("user", "modified", "version"),
                    (
                        "secret_link",
                        "secret_link_view",
                    ),
                ),
            },
        ),
    )

    inlines = [
        TweetInline,
        RepublisherInline,
        CorrectionInline,
        LetterInline,  # CommissionInline,
    ]

    @admin.display(description="new_edit")
    def new_edit(self, obj):
        return mark_safe(
            '<a href="%s?edit=y">%s</a>' % (obj.get_absolute_url(), obj.title)
        )

    new_edit.allow_tags = True
    new_edit.short_description = "New editor"

    @admin.display(description="old_edit")
    def old_edit(self, obj):
        return mark_safe(
            '<a href="%s?edit=y">%s</a>'
            % (reverse("admin:newsroom_article_change", args=[obj.pk]), "Old edit")
        )

    old_edit.allow_tags = True
    old_edit.short_description = "Old editor"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # self.list_display_links = (None, )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        return super(ArticleAdmin, self).changelist_view(
            request, extra_context=extra_context
        )

    def save_model(self, request, obj, form, change):
        obj.user = request.user
        obj.history_user = request.user
        obj.save()
        clash_msg = utils.slug_clash_message(obj)
        if clash_msg:
            self.message_user(request, clash_msg, level=messages.WARNING)
        for msg in utils.pasted_image_messages(obj):
            self.message_user(request, msg, level=messages.WARNING)
        private_originals.tell_editor(request, obj)

    class Media:
        css = {"all": ("/static/newsroom/css/admin_enhance.css",)}
        js = [
            "//cdn.ckeditor.com/4.14.0/standard-all/ckeditor.js",
            "/static/newsroom/js/ck_styles.js?v=20261127",
            "/static/newsroom/js/ck_init_admin.js?v=20270102",
            "/static/newsroom/js/statistics.js?v=20220203",
            "/static/newsroom/js/admin_enhance.js?v=20220203",
            "/static/socialmedia/js/tweets.js?v=20220203",
        ]


class CategoryAdmin(admin.ModelAdmin):
    prepopulated_fields = {"slug": ("name",)}


class RegionAdmin(admin.ModelAdmin):
    prepopulated_fields = {"slug": ("name",)}


class TopicAdmin(admin.ModelAdmin):
    search_fields = [
        "name",
        "slug",
    ]
    list_display = ("name", "num_articles", "num_qanda")
    prepopulated_fields = {"slug": ("name",)}

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        queryset = queryset.annotate(
            num_articles=Count("article", distinct=True),
            num_qanda=Count("qanda", distinct=True),
        )
        return queryset

    def num_articles(self, obj):
        return obj.num_articles

    num_articles.admin_order_field = "num_articles"

    def num_qanda(self, obj):
        return obj.num_qanda

    num_qanda.admin_order_field = "num_qanda"

    def total(self, obj):
        return obj.total

    total.admin_order_field = "total"


class ArticleHistoryAdmin(admin.ModelAdmin):
    """Read-only log of changes to articles. Anyone who may edit articles
    may view it. The detail page shows a diff of each changed field.
    """

    list_display = ("created", "article_link", "user", "changed_fields")
    list_select_related = ("article", "user")
    search_fields = ["article__title"]
    date_hierarchy = "created"
    change_form_template = "admin/newsroom/articlehistory/change_form.html"

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm(
            "newsroom.change_article"
        ) or super().has_view_permission(request, obj)

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Article", ordering="article")
    def article_link(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            obj.article.get_absolute_url(),
            str(obj.article),
        )

    @admin.display(description="Fields changed")
    def changed_fields(self, obj):
        return ", ".join(
            history_diff.label(name)
            for name in models.ArticleHistory.TRACKED_FIELDS
            if name in obj.fields_changed
        )

    def change_view(self, request, object_id, form_url="", extra_context=None):
        entry = self.get_object(request, object_id)
        extra_context = extra_context or {}
        if entry is not None:
            extra_context.update(self.history_context(request, entry))
        return super().change_view(request, object_id, form_url, extra_context)

    def get_urls(self):
        return [
            path(
                "<path:object_id>/revert/<str:field>/",
                self.admin_site.admin_view(self.revert_view),
                name="newsroom_articlehistory_revert",
            ),
        ] + super().get_urls()

    @staticmethod
    def can_revert(request):
        return request.user.has_perm("newsroom.change_article")

    def revert_view(self, request, object_id, field):
        """Put one field of the article back to its value before this
        change. The revert is saved as an ordinary edit, so it gets its own
        history entry.
        """
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        if not self.can_revert(request):
            raise PermissionDenied
        if field not in models.ArticleHistory.REVERTIBLE_FIELDS:
            raise Http404("This field can't be reverted.")
        entry = get_object_or_404(models.ArticleHistory, pk=object_id)
        found, previous = entry.previous_value(field)
        if not found or field not in entry.fields_changed:
            raise Http404("This change has nothing to revert for this field.")
        label = history_diff.label(field)
        article = models.Article.objects.get(pk=entry.article_id)
        if getattr(article, field) == previous:
            messages.info(request, f"{label} already has that value.")
        elif hidden := private_originals.brings_back(previous, getattr(article, field)):
            messages.error(
                request,
                f"{label} was not changed. The earlier version has {hidden}, which has "
                "since been redacted. Copy the text you need into the article instead.",
            )
        else:
            setattr(article, field, previous)
            article.user = request.user
            article.history_user = request.user
            article.save()
            messages.success(
                request, f"{label} reverted to its value before this change."
            )
        return redirect(
            reverse("admin:newsroom_articlehistory_changelist")
            + f"?article__id__exact={entry.article_id}"
        )

    def history_context(self, request, entry):
        sections = []
        for name in models.ArticleHistory.TRACKED_FIELDS:
            if name not in entry.fields_changed:
                continue
            found, previous = entry.previous_value(name)
            section = history_diff.field_section(
                name, found, previous, entry.fields_changed[name]
            )
            if (
                found
                and name in models.ArticleHistory.REVERTIBLE_FIELDS
                and self.can_revert(request)
            ):
                section["revert_url"] = reverse(
                    "admin:newsroom_articlehistory_revert", args=[entry.pk, name]
                )
                section["changes_since"] = entry.changes_since(name)
            sections.append(section)
        ids = list(
            models.ArticleHistory.objects.filter(article_id=entry.article_id)
            .order_by("created", "pk")
            .values_list("pk", flat=True)
        )
        position = ids.index(entry.pk)

        def entry_url(pk):
            return reverse("admin:newsroom_articlehistory_change", args=[pk])

        return {
            "entry": entry,
            "fields": [s for s in sections if s["field"] != "body"],
            "body": next((s for s in sections if s["field"] == "body"), None),
            "position": position + 1,
            "total": len(ids),
            "previous_url": entry_url(ids[position - 1]) if position > 0 else None,
            "next_url": (
                entry_url(ids[position + 1]) if position < len(ids) - 1 else None
            ),
            "all_url": reverse("admin:newsroom_articlehistory_changelist")
            + f"?article__id__exact={entry.article_id}",
            "edit_url": entry.article.get_absolute_url() + "?edit=y",
        }


admin.site.register(models.Article, ArticleAdmin)
admin.site.register(models.ArticleHistory, ArticleHistoryAdmin)
admin.site.register(models.UserEdit)
admin.site.register(models.Category, CategoryAdmin)
admin.site.register(models.Region, RegionAdmin)
admin.site.register(models.Topic, TopicAdmin)


class AuthorForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super(AuthorForm, self).__init__(*args, **kwargs)
        self.fields["email"].required = True


class AuthorAdmin(admin.ModelAdmin):
    form = AuthorForm
    list_display = (
        "last_name",
        "first_names",
        "created",
        "email",
        "freelancer",
        "level",
        "bonus_off",
    )
    list_editable = ("email", "freelancer", "level", "bonus_off")
    search_fields = [
        "last_name",
        "first_names",
    ]
    # inlines = [
    #    InvoiceInline,
    # ]
    raw_id_fields = ("user",)
    autocomplete_lookup_fields = {
        "fk": [
            "user",
        ],
    }


class CorrectionAdmin(admin.ModelAdmin):
    list_display = (
        "article",
        "update_type",
        "use_html",
        "created",
        "modified",
    )
    list_editable = (
        "update_type",
        "use_html",
    )
    list_filter = [
        "update_type",
        "use_html",
    ]
    ordering = [
        "-modified",
    ]
    search_fields = [
        "text",
        "article__title",
    ]
    raw_id_fields = ("article",)
    autocomplete_lookup_fields = {
        "fk": [
            "article",
        ],
    }


class WetellAdmin(admin.ModelAdmin):
    list_display = ["pk", "service", "published", "created", "modified"]
    ordering = ["-modified"]
    search_fields = ["data"]


admin.site.register(models.Author, AuthorAdmin)
admin.site.register(models.MostPopular)
admin.site.register(models.Correction, CorrectionAdmin)
admin.site.register(models.WetellBulletin, WetellAdmin)


class VideoChapterInline(admin.TabularInline):
    model = models.VideoChapter
    extra = 4


class VideoContributorInlineForm(forms.ModelForm):
    roles = VideoRolesField(label="What they did")

    class Meta:
        model = models.VideoContributor
        fields = "__all__"


class VideoContributorInline(admin.TabularInline):
    """The credits, and what each of them is paid. Publishing the video raises
    the payment items; see payment.models.create_video_payments."""

    model = models.VideoContributor
    form = VideoContributorInlineForm
    extra = 3
    raw_id_fields = [
        "author",
    ]
    autocomplete_lookup_fields = {
        "fk": [
            "author",
        ],
    }
    fields = [
        "author",
        "roles",
        "note",
        "position",
        "no_payment",
        "payment",
    ]
    readonly_fields = [
        "payment",
    ]

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))
        if not request.user.has_perm("payment.change_commission"):
            fields.remove("payment")
        return fields

    def get_readonly_fields(self, request, obj=None):
        return [
            field
            for field in super().get_readonly_fields(request, obj)
            if field in self.get_fields(request, obj)
        ]

    def payment(self, contributor):
        """What has been raised for this person on this video, or a link to
        raise it by hand."""
        if contributor.pk is None or contributor.author_id is None:
            return "Save to see payments"
        if contributor.no_payment:
            return "Not paid"
        items = Commission.objects.filter(
            video_id=contributor.video_id,
            invoice__author_id=contributor.author_id,
            deleted=False,
        ).select_related("invoice", "invoice__author")
        rows = [
            '<a href="{}">{} {}</a>'.format(
                reverse(
                    "payments:invoice.detail",
                    args=[item.invoice.author_id, item.invoice.invoice_num],
                ),
                item.commission_due,
                item.invoice.get_status_display(),
            )
            for item in items
        ]
        if not rows:
            rows.append(
                '<a href="{}?author={}&amp;video={}" target="_blank">'
                "Raise payment</a>".format(
                    reverse("payments:commissions.detail.add"),
                    contributor.author_id,
                    contributor.video_id,
                )
            )
        return mark_safe("<br />".join(rows))


class VideoAdminForm(forms.ModelForm):
    class Meta:
        model = models.Video
        fields = "__all__"
        widgets = {
            # gu-ckeditor is what ck_init_admin.js attaches the editor to
            "body": forms.Textarea(attrs={"class": "gu-ckeditor", "rows": 20}),
        }


class VideoAdmin(admin.ModelAdmin):
    form = VideoAdminForm
    inlines = [
        VideoContributorInline,
        VideoChapterInline,
    ]
    list_display = [
        "title",
        "category",
        "duration",
        "published",
        "promote",
        "include_on_home",
        "pin_to_home",
    ]
    list_filter = [
        "category",
        "promote",
        "include_on_home",
        "pin_to_home",
    ]
    date_hierarchy = "published"
    ordering = ["-published"]
    search_fields = ["title", "summary", "youtube_id"]
    prepopulated_fields = {"slug": ("title",)}
    raw_id_fields = [
        "authors",
        "topics",
        "related_articles",
    ]
    autocomplete_lookup_fields = {
        "m2m": [
            "authors",
            "topics",
            "related_articles",
        ],
    }
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "title",
                    "slug",
                    "youtube_id",
                    "duration",
                    "category",
                )
            },
        ),
        (
            "Words",
            {"fields": ("summary", "body", "credits")},
        ),
        (
            "Credit",
            {"fields": ("authors", "byline")},
        ),
        (
            "Thumbnail",
            {
                "classes": ("collapse",),
                "description": "Only needed to override the thumbnail "
                "YouTube generates.",
                "fields": ("thumbnail", "thumbnail_alt"),
            },
        ),
        (
            "Links",
            {"fields": ("topics", "related_articles")},
        ),
        (
            "Publishing",
            {
                "fields": (
                    "published",
                    "promote",
                    "include_on_home",
                    "pin_to_home",
                )
            },
        ),
        (
            "Copyright and licence",
            {
                "classes": ("collapse",),
                "description": "Videos are not published under Creative "
                "Commons. Only change this where a video carries a different "
                "licence, for example because of third-party footage.",
                "fields": ("copyright",),
            },
        ),
    )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        private_originals.tell_editor(request, obj)

    class Media:
        js = [
            "//cdn.ckeditor.com/4.14.0/standard-all/ckeditor.js",
            "/static/newsroom/js/ck_styles.js?v=20261127",
            "/static/newsroom/js/ck_init_admin.js?v=20270102",
        ]


class VideoCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "label", "position", "count_videos"]
    ordering = ["position", "name"]
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ["name"]


admin.site.register(models.Video, VideoAdmin)
admin.site.register(models.VideoCategory, VideoCategoryAdmin)
admin.site.register(models.FlatPageImage)


class FlatPageImageInline(admin.StackedInline):
    model = models.FlatPageImage
    can_delete = False


class CustomFlatPageForm(forms.ModelForm):
    template_name = forms.ChoiceField(
        choices=[
            ("", "---------"),
            ("flatpages/default.html", "Default template"),
            ("flatpages/raw-html.html", "Raw HTML"),
            ("flatpages/header_image.html", "Header Image"),
            ("flatpages/landing.html", "Landing page (head tags from content)"),
        ],
        required=False,
        label=_("Template"),
    )

    class Meta:
        model = FlatPage
        fields = "__all__"


# Define a new FlatPageAdmin
class FlatPageAdmin(FlatPageAdmin):
    form = CustomFlatPageForm
    fieldsets = (
        (None, {"fields": ("url", "title", "content", "sites")}),
        (
            _("Advanced options"),
            {
                "classes": ("collapse",),
                "fields": (
                    "registration_required",
                    "template_name",
                ),
            },
        ),
    )
    inlines = (FlatPageImageInline,)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        private_originals.tell_editor(request, obj)

    class Media:
        css = {"all": ("/static/newsroom/css/admin_enhance.css",)}
        js = [
            "//cdn.ckeditor.com/4.14.0/standard-all/ckeditor.js",
            "/static/newsroom/js/ck_styles.js?v=20261127",
            "/static/newsroom/js/ck_init_admin.js?v=20270102",
        ]


@admin.register(models.RedactedPhoto)
class RedactedPhotoAdmin(admin.ModelAdmin):
    list_display = ("redacted_photo", "original_photo", "status", "user", "created")
    list_display_links = None
    list_select_related = ("user",)
    search_fields = ("original", "redacted")
    actions = ("make_public", "make_private")

    def get_queryset(self, request):
        return super().get_queryset(request).filter(saved=True)

    def has_module_permission(self, request):
        return request.user.is_staff

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # the private file would be lost

    def has_move_permission(self, request):
        return request.user.has_perm("newsroom.change_article")

    @admin.display(description="Redacted photo")
    def redacted_photo(self, record):
        url = default_storage.url(record.redacted)
        return format_html('<a href="{}">{}</a>', url, record)

    @admin.display(description="Original")
    def original_photo(self, record):
        url = reverse("newsroom:photos.original", args=[record.pk])
        name = record.original.removeprefix("uploads/images/")
        return format_html('<a href="{}">{}</a>', url, name)

    @admin.display(description="Status")
    def status(self, record):
        state, uses = private_originals.status(record)
        return {
            "private": "Staff only",
            "public": "Public, chosen by the editor",
            "failed": "Public, because it could not be moved",
            "used": "Public, because it is used in ",
            "copy": "Staff only, but a copy is used in ",
        }[state] + get_text_list(uses, "and")

    @admin.action(description="Make the originals staff only", permissions=["move"])
    def make_private(self, request, queryset):
        private_originals.make_private(queryset.filter(made_private=None))
        for record in queryset.all():
            state, uses = private_originals.status(record)
            level = {"private": messages.SUCCESS, "failed": messages.ERROR}
            self.message_user(
                request,
                f"{record.original}: {self.status(record)}",
                level.get(state, messages.WARNING),
            )

    @admin.action(description="Make the originals public", permissions=["move"])
    def make_public(self, request, queryset):
        for record in queryset:
            if private_originals.original_file(record, public=False) is None:
                record.hide_original = False
                record.save(update_fields=["hide_original", "modified"])
                self.message_user(request, f"{record.original} stays public.")
                continue
            try:
                private_originals.make_public(record)
            except (OSError, private_originals.PrivateError) as e:
                logger.warning("Could not put back %s", record.original, exc_info=True)
                reason = e if isinstance(e, private_originals.PrivateError) else ""
                self.message_user(
                    request,
                    f"{record.original} could not be put back. {reason}",
                    messages.ERROR,
                )
            else:
                self.message_user(request, f"{record.original} is now public.")


# Re-register FlatPageAdmin
admin.site.unregister(FlatPage)
admin.site.register(FlatPage, FlatPageAdmin)
