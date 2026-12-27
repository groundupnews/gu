import datetime
import json
import os
import re
from unittest import mock
from decimal import *

from bs4 import BeautifulSoup as bs
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from letters.models import Letter
from newsroom import utils
from newsroom.models import (
    Article,
    ArticleHistory,
    Category,
    RedactedPhoto,
    Topic,
    Author,
    Correction,
    MostPopular,
    MostDeeplyRead,
    Video,
    VideoCategory,
    VideoChapter,
    VideoContributor,
    extract_youtube_id,
)
from blocks.models import Block, BlockGroup
from blocks.models import Group as BlockGroup_Group
from republisher.models import Republisher, RepublisherArticle
import republisher.management.commands.emailrepublishers as emailrepublishers
import newsroom.management.commands.notifycorrections as notifycorrections
from pgsearch.utils import searchArticlesAndPhotos
from django.contrib.sites.models import Site
from django.contrib.auth.models import User
from django.contrib.auth.models import Permission
from django.contrib.flatpages.models import FlatPage
from django.contrib.messages import get_messages
from django.urls import reverse


# The video form and the admin both carry a contributors inline, so a post that
# leaves the credits alone still has to send its management form.
NO_CONTRIBUTORS = {
    "contributors-TOTAL_FORMS": "0",
    "contributors-INITIAL_FORMS": "0",
    "contributors-MIN_NUM_FORMS": "0",
    "contributors-MAX_NUM_FORMS": "1000",
}


def main_markup(response):
    """Just the page body. base.html inlines every stylesheet, so asserting an
    id or class against the whole response matches the CSS, not the markup."""
    html = response.content.decode()
    start = html.index('<main id="main-content">')
    return html[start : html.index("</main>", start)]


class HtmlCleanUp(TestCase):
    def test_html_cleaners(self):
        """HTML is correctly cleaned"""

        html = "<p class='plod'></p><p>Hello</p><p class=''> &nbsp; </p><p class='test'> Good bye </p>"
        self.assertEqual(
            utils.remove_unnecessary_white_space(html),
            "<p>Hello</p><p class='test'> Good bye </p>",
        )

        html = bs(
            '<p><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg" style="width: 1382px; height: 1037px;" /></p><p class="caption">This is the caption.</p>',
            "html.parser",
        )
        self.assertEqual(
            str(utils.replaceImgHeightWidthWithClass(html)),
            '<p><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg"/></p><p class="caption">This is the caption.</p>',
            "html.parser",
        )

        html = bs(
            '<p><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg" style="width: 1382px; height: 1037px;" /></p><p class="caption">This is the caption.</p>',
            "html.parser",
        )
        # self.assertEqual(str(utils.replacePImgWithFigureImg(html)),
        #                 '<figure><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg" style="width: 1382px; height: 1037px;"/><figcaption>This is the caption.</figcaption></figure>')
        html = '<p><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg" style="width: 1382px; height: 1037px;" /></p><p class="caption">This is the caption.</p>'
        self.assertEqual(
            utils.replaceBadHtmlWithGood(html),
            '<p><img alt="" src="/media/uploads/church-SiyavuyaKhaya-20150128.jpg"/></p><p class="caption">This is the caption.</p>',
        )
        html1 = (
            "<p>The dog ran away.</p>"
            "<p>The dog -- ran away.</p>"
            "<p>The dog --- ran away.</p>"
            "<p>The dog--ran away.</p>"
            "<p>The dog---ran away.</p>"
        )
        html2 = (
            "<p>The dog ran away.</p>"
            "<p>The dog – ran away.</p>"
            "<p>The dog — ran away.</p>"
            "<p>The dog--ran away.</p>"
            "<p>The dog---ran away.</p>"
        )
        html3 = str(utils.processDashes(bs(html1, "html.parser")))
        self.assertEqual(html2, html3)


class ArticleTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.client = Client()

        topic = Topic()
        topic.name = "government"
        topic.slug = "government"
        topic.save()

        category = Category()
        category.name = "Feature"
        category.slug = "feature"
        category.save()

        category = Category()
        category.name = "Photo essay"
        category.slug = "photo-essay"
        category.save()

        category = Category()
        category.name = "Opinion"
        category.slug = "opinion"
        category.save()

        category = Category()
        category.name = "Photo"
        category.slug = "photo"
        category.save()

        category = Category()
        category.name = "News"
        category.slug = "news"
        category.save()

        a = Article()
        a.title = "Test article 1"
        a.body = "<p>The quick brown fox jumps over the lazy dog.</p>"
        a.slug = "test-article-1"
        a.category = Category.objects.get(name="News")
        a.external_primary_image = "http://www.w3schools.com/html/pic_mountain.jpg"
        a.save()
        a.publish_now()

        a = Article()
        a.title = "Test article 2"
        a.subtitle = "Dogs and things"
        a.body = "<p>How now brown cow.</p>"
        a.slug = "test-article-2"
        a.category = Category.objects.get(slug="opinion")
        a.save()
        a.publish_now()

        author = Author()
        author.first_names = "Joe"
        author.last_name = "Bloggs"
        author.email = "joebloggs@example.com"
        author.save()
        a.author_01 = author
        a.save()

    def test_articles(self):
        articles = Article.objects.all()
        self.assertEqual(len(articles), 2)
        articles = Article.objects.published()
        self.assertEqual(len(articles), 2)
        article = Article.objects.published()[1]
        self.assertEqual(article.title, "Test article 1")
        self.assertEqual(
            article.cached_primary_image,
            "http://www.w3schools.com/html/pic_mountain.jpg",
        )
        article = Article.objects.published()[0]
        self.assertEqual(article.title, "Test article 2")

    def test_pages(self):
        client = Client()
        response = client.get("/article/test-article-1/")
        self.assertEqual(response.status_code, 200)
        client = Client()
        response = client.get("/article/test-article-2/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/article/no-exist/")
        self.assertEqual(response.status_code, 404)
        response = client.get("/content/test-article-1/")
        self.assertEqual(response.status_code, 302)
        response = client.get("/category/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/category/News/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/category/news/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/category/Opinion/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/category/opinion/")
        self.assertEqual(response.status_code, 200)
        response = client.get("/topic/")
        self.assertEqual(response.status_code, 200)
        topic = Topic.objects.all()[0]
        url = reverse(
            "newsroom:topic.detail",
            args=[
                topic,
            ],
        )
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        response = client.get("/author/")
        self.assertEqual(response.status_code, 200)
        author = Author.objects.all()[0]
        url = "/author/" + str(author.pk) + "/"
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        url = reverse("newsroom:author.add")
        response = client.get(url)
        url = reverse("newsroom:topic_create")
        response = client.get(url)
        self.assertEqual(response.status_code, 302)
        reponse = client.get(url)
        self.assertEqual(response.status_code, 302)

        user = User.objects.create_user("staff", "staff@example.com", "abcde")
        user.is_staff = True
        user.is_active = True
        permission1 = Permission.objects.get(name="Can add author")
        user.user_permissions.add(permission1)
        permission2 = Permission.objects.get(name="Can change author")
        user.user_permissions.add(permission2)
        permission3 = Permission.objects.get(name="Can add topic")
        user.user_permissions.add(permission3)
        permission4 = Permission.objects.get(name="Can change topic")
        user.user_permissions.add(permission4)
        user.save()

        staff = Client()
        staff.login(username="staff", password="abcde")
        url = reverse(
            "newsroom:author.update",
            args=[
                author.pk,
            ],
        )
        response = staff.get(url)
        self.assertEqual(response.status_code, 200)

        response = staff.get(url)
        self.assertEqual(response.status_code, 200)
        url = reverse(
            "newsroom:topic_update",
            args=[
                topic.pk,
            ],
        )
        response = staff.get(url)
        self.assertEqual(response.status_code, 200)

    def test_duplicate_save(self):
        # Published articles keep whatever slug they are given, so the
        # database's unique constraint must still reject a duplicate.
        a = Article()
        a.title = "Some other title"
        a.category = Category.objects.get(name__iexact="news")
        a.slug = "test-article-1"
        a.published = timezone.now()
        with self.assertRaises(IntegrityError):
            a.save()

    def test_published(self):
        num_published = Article.objects.published().count()
        a = Article()
        a.title = "Test article 3"
        a.slug = "test-article-3"
        a.category = Category.objects.get(name="News")
        a.published = timezone.now()
        a.save()
        num_published_now = Article.objects.published().count()
        self.assertEqual(num_published + 1, num_published_now)
        a = Article()
        a.title = "Test article 4"
        a.category = Category.objects.get(name="News")
        a.slug = "test-article-4"
        a.published = timezone.now() + datetime.timedelta(hours=10)
        a.save()
        num_published_now = Article.objects.published().count()
        self.assertEqual(num_published + 1, num_published_now)
        self.assertEqual(a.is_published(), False)

    def test_serialize(self):
        num_published = Article.objects.published().count()
        self.assertTrue(num_published > 0)
        from django.core import serializers

        data = serializers.serialize("xml", Article.objects.published())
        objs = serializers.deserialize("xml", data)
        self.assertTrue(len(list(objs)) == num_published)

    def test_letter(self):
        letter = Letter()
        article = Article.objects.published()[0]
        letter.article = article
        letter.byline = "John Doe"
        letter.email = "johndoe@example.com"
        letter.title = "Test"
        letter.text = "Dear sir. This is a test"
        letter.rejected = False
        letter.published = timezone.now()
        letter.save()
        count = Letter.objects.published().count()
        self.assertEqual(count, 1)
        letter = Letter.objects.published()[0]

        c = Client()
        url = reverse("letters:letter_thanks")
        response = c.get(url)
        self.assertEqual(response.status_code, 200)
        url = reverse("letters:letter_to_editor", args=(article.pk,))
        response = c.get(url)
        self.assertEqual(response.status_code, 200)

        letter = Letter()
        article = Article.objects.published()[0]
        letter.article = article
        letter.byline = "Jane Smith"
        letter.email = "janedoe@this_is_an_invalid_domain.com"
        letter.title = "Test"
        letter.text = "Dear Madam. This is a test"
        letter.rejected = True
        letter.save()

        from letters.management.commands import processletters

        processletters.process()
        letters = Letter.objects.all()
        for l in letters:
            self.assertEqual(l.notified_letter_writer, True)

    def test_preview(self):
        article = Article.objects.get(slug="test-article-1")
        client = Client()
        response = client.get("/prev_gen/" + str(article.pk))
        self.assertEqual(response.status_code, 302)
        response = client.get("/prev_gen/test-article-1/")
        self.assertEqual(response.status_code, 404)
        article = Article.objects.get(slug="test-article-1")
        self.assertTrue(len(article.secret_link) > 40)
        user = User.objects.create_user("admin", "admin@example.com", "abcde")
        user.is_staff = True
        user.is_active = True
        permission = Permission.objects.get(name="Can change article")
        user.user_permissions.add(permission)
        user.save()
        client.login(username="admin", password="abcde")
        response = client.get("/prev_gen/" + str(article.pk))
        self.assertEqual(response.status_code, 302)
        article = Article.objects.get(slug="test-article-1")
        self.assertTrue(len(article.secret_link) > 0)
        response = client.get("/preview/" + article.secret_link + "/")
        self.assertEqual(response.status_code, 302)
        article.published = None
        article.save()
        response = client.get("/preview/" + article.secret_link + "/")
        self.assertEqual(response.status_code, 200)

    def test_secret_link_is_secure_token(self):
        links = []
        for slug in ["test-article-1", "test-article-2"]:
            article = Article.objects.get(slug=slug)
            article.secret_link = ""
            article.secret_link_view = "r"
            article.save()
            self.assertEqual(len(article.secret_link), 43)
            self.assertRegex(article.secret_link, r"^[A-Za-z0-9_-]+$")
            links.append(article.secret_link)
        self.assertNotEqual(links[0], links[1])

    def test_search(self):
        articles = searchArticlesAndPhotos("cow dog")
        self.assertEqual(len(articles), 1)

    def test_corrections(self):
        article = Article.objects.get(slug="test-article-1")
        client = Client()
        response = client.get(reverse("newsroom:correction.list"))
        self.assertEqual(response.status_code, 200)
        user = User.objects.create_user("admin", "admin@example.com", "abcde")
        user.is_staff = True
        user.is_active = True
        permission = Permission.objects.get(name="Can add correction")
        user.user_permissions.add(permission)
        permission = Permission.objects.get(name="Can change correction")
        user.user_permissions.add(permission)
        permission = Permission.objects.get(name="Can delete correction")
        user.user_permissions.add(permission)
        user.save()
        client.login(username="admin", password="abcde")
        response = client.get(
            reverse("newsroom:correction.create") + "?article_pk=" + str(article.pk)
        )
        self.assertEqual(response.status_code, 200)
        correction = Correction()
        correction.article = article
        correction.update_type = "C"
        correction.text = "This is a test of the corrections."
        correction.save()
        correction = Correction.objects.get(pk=correction.pk)
        response = client.get(
            reverse("newsroom:correction.update", args=[correction.pk])
            + "?article_pk="
            + str(correction.article.pk)
        )
        self.assertEqual(response.status_code, 200)
        response = client.get(
            reverse("newsroom:correction.delete", args=[correction.pk])
            + "?article_pk="
            + str(correction.article.pk)
        )
        self.assertEqual(response.status_code, 200)
        response = client.get(reverse("newsroom:article.add"))
        self.assertEqual(response.status_code, 200)

        client = Client()
        response = client.get(reverse("newsroom:correction.update", args=[1]))
        self.assertEqual(response.status_code, 302)
        response = client.get(reverse("newsroom:correction.delete", args=[1]))
        self.assertEqual(response.status_code, 302)
        response = client.get(
            reverse("newsroom:correction.create") + "?article_pk=" + str(article.pk)
        )
        self.assertEqual(response.status_code, 302)
        response = client.get(reverse("newsroom:article.add"))
        self.assertEqual(response.status_code, 302)

    def test_flatpages(self):
        f = FlatPage()
        f.url = "/about/"
        f.title = "About page"
        f.content = "<p>About</p>"
        f.save()
        s = Site.objects.all()[0]
        f.sites.add(s)
        f.save()
        client = Client()
        response = client.get("/about/")
        self.assertEqual(response.status_code, 200)

    def test_landing_flatpage_head(self):
        f = FlatPage.objects.create(
            url="/landing-test/",
            title="Landing test",
            template_name="flatpages/landing.html",
            content=(
                '<template data-landing-head><meta name="description" content="Landing description">'
                '<script type="application/ld+json">{"url": "__PAGE_URL__", "publisher": "__SITE_URL__/#publisher"}</script>'
                "</template><p>Landing body</p>"
            ),
        )
        f.sites.add(Site.objects.all()[0])
        response = Client().get("/landing-test/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        head = html[: html.index("</head>")]
        # head tags move into <head>, with the placeholders filled in
        self.assertIn('<meta name="description" content="Landing description">', head)
        self.assertIn('"url": "http://testserver/landing-test/"', head)
        self.assertIn('"publisher": "http://testserver/#publisher"', head)
        # the site-wide default description is replaced, not duplicated
        self.assertEqual(head.count('name="description"'), 1)
        # the body keeps the content but not the head block
        body = html[html.index("</head>") :]
        self.assertIn("<p>Landing body</p>", body)
        self.assertNotIn("data-landing-head", body)

    def add_corrections(self, articles):
        j = 0
        for a in articles:
            if j % 2 == 0:
                notify_republishers = True
            else:
                notify_republishers = False
            j = j + 1
            for i in range(2):
                if i == 1:
                    update_type = "C"
                else:
                    update_type = "U"
                Correction.objects.create(
                    article=a,
                    update_type=update_type,
                    text="We corrected the spelling of John Bloggs",
                    notify_republishers=notify_republishers,
                )

    def test_correction_republisher_notification(self):
        for i in range(5):
            Republisher.objects.create(
                name="Name" + str(i),
                email_addresses="email"
                + str(i)
                + "a@example.com,"
                + "email"
                + str(i)
                + "b@example.com",
                message="Dear republisher " + str(i),
                slug="republisher" + str(i),
            )
        republishers = Republisher.objects.all()
        articles = Article.objects.published()
        for a in articles:
            for r in republishers:
                republisher_article = RepublisherArticle.objects.create(
                    article=a, republisher=r
                )
        res = emailrepublishers.process()
        self.assertEqual(res["failures"], 0)
        self.assertEqual(res["successes"], len(articles) * len(republishers))
        # We add a bunch of corrections, process them twice. Then repeat.
        self.add_corrections(articles)
        res = notifycorrections.process(1)
        self.assertEqual(res["failures"], 0)
        self.assertEqual(res["successes"], 10)
        # Repeat with nothing happening
        res = notifycorrections.process(1)
        self.assertEqual(res["failures"], 0)
        self.assertEqual(res["successes"], 0)
        # And repeat from the top
        self.add_corrections(articles)
        res = notifycorrections.process(1)
        self.assertEqual(res["failures"], 0)
        self.assertEqual(res["successes"], 10)
        # Repeat with nothing happening
        res = notifycorrections.process(1)
        self.assertEqual(res["failures"], 0)
        self.assertEqual(res["successes"], 0)


class ArticleHistoryTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.news = Category.objects.create(name="News", slug="news")
        cls.opinion = Category.objects.create(name="Opinion", slug="opinion")
        cls.topic = Topic.objects.create(name="Health", slug="health")
        cls.editor = User.objects.create_user("editor", "editor@example.com", "x")
        cls.editor.is_staff = True
        cls.editor.save()
        cls.editor.user_permissions.add(
            Permission.objects.get(codename="change_article"),
            Permission.objects.get(codename="add_article"),
        )

    def entries(self, article):
        return list(article.history.order_by("created", "pk"))

    def test_first_save_records_every_tracked_field(self):
        article = Article(title="Hello", body="<p>Text</p>", category=self.news)
        article.history_user = self.editor
        article.save()
        [entry] = self.entries(article)
        self.assertEqual(entry.user, self.editor)
        self.assertEqual(
            set(entry.fields_changed), set(ArticleHistory.TRACKED_FIELDS)
        )
        self.assertEqual(entry.fields_changed["title"], "Hello")
        self.assertEqual(
            entry.fields_changed["category"], {"id": self.news.pk, "name": "News"}
        )
        self.assertIsNone(entry.fields_changed["region"])
        self.assertIsNone(entry.fields_changed["published"])

    def test_save_without_tracked_changes_adds_nothing(self):
        article = Article.objects.create(title="Hello", category=self.news)
        article.save()
        article.editor_feedback = "Needs work"
        article.save()
        self.assertEqual(len(self.entries(article)), 1)

    def test_change_records_only_new_values_of_changed_fields(self):
        article = Article.objects.create(title="Hello", category=self.news)
        article.title = "Goodbye"
        article.category = self.opinion
        article.main_topic = self.topic
        article.stickiness = 2
        article.save()
        article.publish_now()
        first, second, third = self.entries(article)
        self.assertEqual(
            second.fields_changed,
            {
                "title": "Goodbye",
                "category": {"id": self.opinion.pk, "name": "Opinion"},
                "main_topic": {"id": self.topic.pk, "name": "Health"},
                "stickiness": 2,
            },
        )
        self.assertIsNone(second.user)
        self.assertEqual(list(third.fields_changed), ["published"])
        self.assertEqual(
            third.fields_changed["published"],
            ArticleHistory.format_published(article.published),
        )
        self.assertEqual(second.previous_value("title"), (True, "Hello"))
        self.assertEqual(third.previous_value("published"), (True, None))
        self.assertEqual(first.previous_value("title"), (False, None))

    def test_same_publish_time_in_another_time_zone_is_not_a_change(self):
        # The edit form gives the publish time in local time (SAST); the
        # database gives it back in UTC.
        import zoneinfo

        article = Article.objects.create(title="Hello", category=self.news)
        article.publish_now()
        article = Article.objects.get(pk=article.pk)
        count = len(self.entries(article))
        article.published = article.published.astimezone(
            zoneinfo.ZoneInfo("Africa/Johannesburg")
        )
        article.save()
        self.assertEqual(len(self.entries(article)), count)

    def test_publish_time_change_is_recorded_in_utc(self):
        import zoneinfo

        article = Article.objects.create(title="Hello", category=self.news)
        article.published = datetime.datetime(
            2026, 12, 10, 10, 0, tzinfo=zoneinfo.ZoneInfo("Africa/Johannesburg")
        )
        article.save()
        self.assertEqual(
            self.entries(article)[-1].fields_changed,
            {"published": "2026-12-10T08:00:00+00:00"},
        )

    def test_seconds_dropped_by_edit_form_are_not_a_change(self):
        article = Article.objects.create(title="Hello", category=self.news)
        article.publish_now()
        count = len(self.entries(article))
        article.published = article.published.replace(second=0, microsecond=0)
        article.save()
        self.assertEqual(len(self.entries(article)), count)

    def test_byline_change_is_recorded(self):
        article = Article.objects.create(title="Hello", category=self.news)
        author = Author.objects.create(
            first_names="Joe", last_name="Bloggs", email="joe@example.com"
        )
        article.author_01 = author
        article.save()
        entry = self.entries(article)[-1]
        self.assertEqual(list(entry.fields_changed), ["cached_byline"])
        self.assertIn("Joe Bloggs", entry.fields_changed["cached_byline"])

    def test_article_without_history_gets_baseline_entry(self):
        article = Article.objects.create(title="Old title", category=self.news)
        ArticleHistory.objects.all().delete()  # as if from before history
        article.title = "New title"
        article.history_user = self.editor
        article.save()
        baseline, change = self.entries(article)
        self.assertIsNone(baseline.user)
        self.assertEqual(
            set(baseline.fields_changed), set(ArticleHistory.TRACKED_FIELDS)
        )
        self.assertEqual(baseline.fields_changed["title"], "Old title")
        self.assertEqual(change.user, self.editor)
        self.assertEqual(change.fields_changed, {"title": "New title"})

    def test_make_top_story_records_no_user_for_other_articles(self):
        other = Article.objects.create(
            title="Other", category=self.news, stickiness=1
        )
        other.user = self.editor
        other.save()
        article = Article.objects.create(title="Top", category=self.news)
        article.history_user = self.editor
        article.make_top_story()
        other_change = self.entries(other)[-1]
        self.assertEqual(other_change.fields_changed, {"stickiness": 0})
        self.assertIsNone(other_change.user)
        self.assertEqual(self.entries(article)[-1].user, self.editor)

    def test_new_article_view_credits_user(self):
        Category.objects.get_or_create(
            pk=4, defaults={"name": "Default", "slug": "default"}
        )
        self.client.force_login(self.editor)
        response = self.client.post(
            reverse("newsroom:article.add"),
            {"title": "Brand new", "slug": "brand-new"},
        )
        self.assertEqual(response.status_code, 302)
        article = Article.objects.get(title="Brand new")
        [entry] = self.entries(article)
        self.assertEqual(entry.user, self.editor)

    def test_edit_view_credits_user(self):
        other = User.objects.create_user("other", "other@example.com", "x")
        article = Article.objects.create(
            title="Before", category=self.news, slug="before"
        )
        article.user = other
        article.save()
        self.client.force_login(self.editor)
        response = self.client.post(
            article.get_absolute_url(),
            {
                "title": "After",
                "category": self.news.pk,
                "slug": article.slug,
                "version": article.version,
                "byline_style": article.byline_style,
                "summary_image_size": article.summary_image_size,
                "secret_link_view": article.secret_link_view,
                "stickiness": 0,
                "copyright": article.copyright,
                "btn_publish_now": "n",
                "btn_unsticky": "n",
                "btn_top_story": "n",
                "btn_secret_link": "n",
                "btn_full_width": "n",
                "btn_half_width": "n",
                "republishers-TOTAL_FORMS": "0",
                "republishers-INITIAL_FORMS": "0",
                "corrections-TOTAL_FORMS": "0",
                "corrections-INITIAL_FORMS": "0",
            },
        )
        self.assertEqual(response.status_code, 302)
        change = self.entries(article)[-1]
        self.assertEqual(change.fields_changed, {"title": "After"})
        self.assertEqual(change.user, self.editor)

    def test_edit_page_links_to_history(self):
        article = Article.objects.create(
            title="Linked", category=self.news, slug="linked"
        )
        self.client.force_login(self.editor)
        response = self.client.get(article.get_absolute_url() + "?edit=y")
        self.assertContains(
            response,
            reverse("admin:newsroom_articlehistory_changelist")
            + f"?article__id__exact={article.pk}",
        )

    def test_admin_list_filters_by_article_and_detail_shows_changes(self):
        article = Article.objects.create(title="Mine", category=self.news)
        article.title = "Mine <b>changed</b>"
        article.save()
        other = Article.objects.create(title="Someone else's", category=self.news)
        self.client.force_login(self.editor)
        url = reverse("admin:newsroom_articlehistory_changelist")
        response = self.client.get(url + f"?article__id__exact={article.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"{article.pk} Mine")
        self.assertNotContains(response, f"{other.pk} Someone")
        change = self.entries(article)[-1]
        response = self.client.get(
            reverse("admin:newsroom_articlehistory_change", args=[change.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Change 2 of 2")
        self.assertContains(response, "&larr; Previous change</a>")
        self.assertContains(
            response, "<ins> &lt;b&gt;changed&lt;/b&gt;</ins>", html=False
        )
        self.assertNotContains(response, "<b>changed</b>")

    def test_admin_detail_shows_body_diff_and_values(self):
        paras = [f"<p>Paragraph {n}.</p>" for n in range(1, 9)]
        article = Article.objects.create(
            title="Body", category=self.news, body="\n".join(paras)
        )
        paras[4] = "<p>Paragraph five, rewritten.</p>"
        article.body = "\n".join(paras)
        article.category = self.opinion
        article.save()
        self.client.force_login(self.editor)
        first, change = self.entries(article)
        response = self.client.get(
            reverse("admin:newsroom_articlehistory_change", args=[change.pk])
        )
        content = response.content.decode()
        # The second save also adds the tracking pixel to paragraph 5.
        self.assertIn(
            "<del>5.</del><ins>five, rewritten.[tracking pixel]</ins>", content
        )
        self.assertIn("unchanged paragraphs", content)
        self.assertNotIn("Paragraph 1.", content)  # collapsed
        self.assertIn("Paragraph 4.", content)  # context
        self.assertIn('<span class="before">News</span>', content)
        self.assertIn('<span class="after">Opinion</span>', content)
        response = self.client.get(
            reverse("admin:newsroom_articlehistory_change", args=[first.pk])
        )
        self.assertContains(response, "(starting value)")
        self.assertContains(response, "Next change &rarr;</a>", html=False)

    def test_admin_history_is_read_only(self):
        article = Article.objects.create(title="Mine", category=self.news)
        self.client.force_login(self.editor)
        response = self.client.get(
            reverse("admin:newsroom_articlehistory_add")
        )
        self.assertEqual(response.status_code, 403)
        entry = self.entries(article)[0]
        url = reverse("admin:newsroom_articlehistory_change", args=[entry.pk])
        self.client.post(url, {"fields_changed": "{}"})
        entry.refresh_from_db()
        self.assertEqual(entry.fields_changed["title"], "Mine")


class ArticleHistoryRevertTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.news = Category.objects.create(name="News", slug="news")
        cls.opinion = Category.objects.create(name="Opinion", slug="opinion")
        cls.editor = User.objects.create_user("editor", "editor@example.com", "x")
        cls.editor.is_staff = True
        cls.editor.save()
        cls.editor.user_permissions.add(
            Permission.objects.get(codename="change_article")
        )
        cls.reader = User.objects.create_user("reader", "reader@example.com", "x")
        cls.reader.is_staff = True
        cls.reader.save()
        cls.reader.user_permissions.add(
            Permission.objects.get(codename="view_articlehistory")
        )

    def setUp(self):
        self.article = Article.objects.create(
            title="First title", subtitle="First subtitle", category=self.news
        )
        self.article.title = "Second title"
        self.article.category = self.opinion
        self.article.save()
        self.change = self.article.history.order_by("-created", "-pk").first()

    def revert_url(self, field, entry=None):
        entry = entry or self.change
        return reverse("admin:newsroom_articlehistory_revert", args=[entry.pk, field])

    def detail(self, entry=None):
        entry = entry or self.change
        return self.client.get(
            reverse("admin:newsroom_articlehistory_change", args=[entry.pk])
        )

    def test_revert_restores_value_as_a_normal_change(self):
        self.client.force_login(self.editor)
        version = Article.objects.get(pk=self.article.pk).version
        response = self.client.post(self.revert_url("title"))
        self.assertRedirects(
            response,
            reverse("admin:newsroom_articlehistory_changelist")
            + f"?article__id__exact={self.article.pk}",
            fetch_redirect_response=False,
        )
        article = Article.objects.get(pk=self.article.pk)
        self.assertEqual(article.title, "First title")
        self.assertEqual(article.category, self.opinion)  # untouched
        self.assertGreater(article.version, version)
        self.assertEqual(article.user, self.editor)
        latest = article.history.order_by("-created", "-pk").first()
        self.assertEqual(latest.fields_changed, {"title": "First title"})
        self.assertEqual(latest.user, self.editor)

    def test_revert_body(self):
        self.article.body = "<p>New body</p>"
        self.article.save()
        change = self.article.history.order_by("-created", "-pk").first()
        self.client.force_login(self.editor)
        self.client.post(self.revert_url("body", change))
        self.assertEqual(Article.objects.get(pk=self.article.pk).body, "")

    def test_only_title_subtitle_and_body_can_be_reverted(self):
        self.client.force_login(self.editor)
        response = self.client.post(self.revert_url("category"))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Article.objects.get(pk=self.article.pk).category, self.opinion)
        response = self.detail()
        self.assertContains(response, self.revert_url("title"))
        self.assertNotContains(response, self.revert_url("category"))

    def test_field_not_changed_by_entry_cannot_be_reverted(self):
        self.client.force_login(self.editor)
        response = self.client.post(self.revert_url("subtitle"))
        self.assertEqual(response.status_code, 404)

    def test_starting_entry_has_no_revert(self):
        first = self.article.history.order_by("created", "pk").first()
        self.client.force_login(self.editor)
        self.assertNotContains(self.detail(first), "/revert/")
        response = self.client.post(self.revert_url("title", first))
        self.assertEqual(response.status_code, 404)

    def test_revert_needs_post(self):
        self.client.force_login(self.editor)
        response = self.client.get(self.revert_url("title"))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(Article.objects.get(pk=self.article.pk).title, "Second title")

    def test_revert_needs_change_article_permission(self):
        self.client.force_login(self.reader)
        self.assertNotContains(self.detail(), "/revert/")
        response = self.client.post(self.revert_url("title"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Article.objects.get(pk=self.article.pk).title, "Second title")

    def test_warns_when_field_changed_since(self):
        self.client.force_login(self.editor)
        self.assertNotContains(self.detail(), "changed 1 time since")
        self.article.title = "Third title"
        self.article.save()
        self.article.title = "Fourth title"
        self.article.save()
        response = self.detail()
        self.assertContains(response, "It has been changed 2 times since")
        self.assertContains(response, "undo those changes too")

    def test_revert_when_already_that_value_adds_no_entry(self):
        self.article.title = "First title"
        self.article.save()
        count = self.article.history.count()
        self.client.force_login(self.editor)
        response = self.client.post(self.revert_url("title"), follow=True)
        self.assertContains(response, "Title already has that value.")
        self.assertEqual(self.article.history.count(), count)


class HistoryDiffTest(TestCase):
    def test_inline_diff_marks_words_and_escapes(self):
        from newsroom.history_diff import inline_diff

        self.assertEqual(
            inline_diff("The <b>cat</b> sat", "The <b>dog</b> sat"),
            "The &lt;b&gt;<del>cat</del><ins>dog</ins>&lt;/b&gt; sat",
        )

    def test_inline_diff_joins_changes_split_by_spaces(self):
        from newsroom.history_diff import inline_diff

        self.assertEqual(
            inline_diff("date is the end of the year.", "date is February 2027."),
            "date is <del>the end of the year.</del><ins>February 2027.</ins>",
        )

    def test_block_diff_collapses_unchanged_paragraphs(self):
        from newsroom.history_diff import block_diff

        old = "".join(f"<p>{n}</p>" for n in range(10))
        new = old.replace("<p>5</p>", "<p>five</p>")
        kinds = [row["kind"] for row in block_diff(old, new)]
        self.assertEqual(
            kinds, ["skipped", "same", "changed", "same", "skipped"]
        )
        rows = block_diff(old, new)
        self.assertEqual(rows[0]["count"], 4)
        self.assertEqual(rows[-1]["count"], 3)

    def test_publish_time_shown_in_local_time(self):
        from newsroom.history_diff import format_value

        self.assertEqual(
            format_value("published", "2026-12-10T08:00:00+00:00"),
            "10 December 2026, 10:00",
        )


class ArticleDetailTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.topic = Topic.objects.create(name="Test Topic", slug="test-topic")
        cls.category = Category.objects.create(
            name="Test Category", slug="test-category"
        )
        cls.author = Author.objects.create(
            first_names="Test", last_name="Author", email="test@example.com"
        )
        cls.article = Article.objects.create(
            title="Test Article", slug="test-article", category=cls.category
        )
        cls.article.author_01 = cls.author
        cls.article.topics.add(cls.topic)
        cls.article.save()

    def test_article_absolute_url(self):
        self.assertEqual(
            self.article.get_absolute_url(), f"/article/{self.article.slug}/"
        )

    def test_article_str(self):
        self.assertEqual(str(self.article), f"{self.article.pk} {self.article.title}")

    def test_unpublished_article_not_visible(self):
        c = Client()
        response = c.get(self.article.get_absolute_url())
        self.assertEqual(response.status_code, 404)

    def test_published_article_visible(self):
        self.article.publish_now()
        c = Client()
        response = c.get(self.article.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.article.title)

    def test_article_authors(self):
        self.assertEqual(self.article.author_01, self.author)
        self.assertEqual(self.article.author_02, None)

    def test_article_topics(self):
        self.assertIn(self.topic, self.article.topics.all())

    def test_slug_is_made_unique_for_unpublished_duplicate_title(self):
        published = Article.objects.create(
            title="Same headline", category=self.category
        )
        published.publish_now()
        draft = Article.objects.create(title="Same headline", category=self.category)
        self.assertEqual(published.slug, "same-headline")
        self.assertEqual(draft.slug, "same-headline-2")
        draft.save()
        self.assertEqual(draft.slug, "same-headline-2")

    def test_slug_strips_html_from_title(self):
        article = Article.objects.create(
            title="<em>Hamlet</em> review &amp; more", category=self.category
        )
        self.assertEqual(article.slug, "hamlet-review-more")

    def test_slug_is_truncated_to_field_length(self):
        # 245-character title (fits the 250 limit) whose slug would be 244
        # characters, over the slug field's 200.
        title = "word " * 49
        article = Article.objects.create(title=title, category=self.category)
        self.assertLessEqual(len(article.slug), 200)
        self.assertEqual(len(article.slug), 199)  # cut at 200, trailing "-" dropped
        twin = Article.objects.create(title=title, category=self.category)
        self.assertLessEqual(len(twin.slug), 200)
        self.assertTrue(twin.slug.endswith("-2"))

    def test_published_article_slug_is_not_changed(self):
        self.article.publish_now()
        self.article.title = "A new headline"
        self.article.save()
        self.assertEqual(self.article.slug, "test-article")

    def test_slug_clash_is_recorded(self):
        published = Article.objects.create(
            title="Clash headline", category=self.category
        )
        published.publish_now()
        draft = Article.objects.create(title="Clash headline", category=self.category)
        self.assertEqual(draft.slug_clash, published)
        other = Article.objects.create(
            title="A different headline", category=self.category
        )
        self.assertIsNone(other.slug_clash)
        self.assertIsNone(utils.slug_clash_message(other))

    def test_slug_clash_message(self):
        published = Article.objects.create(
            title="<em>Clash</em> headline", category=self.category
        )
        published.publish_now()
        draft = Article.objects.create(
            title="Clash headline", category=self.category
        )
        msg = utils.slug_clash_message(draft)
        self.assertIn('Another article already uses the slug "clash-headline"', msg)
        self.assertIn(f'<a href="{published.get_absolute_url()}">', msg)
        self.assertIn('set to "clash-headline-2"', msg)
        self.assertIn("published ", msg)
        self.assertNotIn("<em>", msg)

    def test_new_article_form_warns_of_slug_clash(self):
        # The new-article form leaves category at the model default (pk 4).
        Category.objects.get_or_create(
            pk=4, defaults={"name": "News", "slug": "news"}
        )
        Article.objects.create(title="Clash headline", category=self.category)
        user = User.objects.create_user("adder", "adder@example.com", "abcde")
        user.is_staff = True
        user.user_permissions.add(Permission.objects.get(name="Can add article"))
        user.save()
        self.client.force_login(user)
        response = self.client.post(
            reverse("newsroom:article.add"),
            {"title": "Clash headline", "slug": "some-typed-slug"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("clash-headline-2", response["Location"])
        msgs = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any("Another article already uses the slug" in m for m in msgs)
        )

    def test_admin_save_warns_of_slug_clash(self):
        from unittest.mock import patch
        from django.contrib import admin as django_admin
        from django.contrib import messages as django_messages
        from django.test import RequestFactory
        from newsroom.admin import ArticleAdmin

        Article.objects.create(title="Clash headline", category=self.category)
        model_admin = ArticleAdmin(Article, django_admin.site)
        request = RequestFactory().post("/admin/")
        request.user = User.objects.create_superuser("boss", "boss@example.com", "x")
        draft = Article(title="Clash headline", category=self.category)
        with patch.object(ArticleAdmin, "message_user") as message_user:
            model_admin.save_model(request, draft, None, False)
        message_user.assert_called_once()
        args, kwargs = message_user.call_args
        self.assertIn("Another article already uses the slug", args[1])
        self.assertEqual(kwargs["level"], django_messages.WARNING)

    def _make_user(self, username, is_staff):
        user = User.objects.create_user(username, f"{username}@example.com", "abcde")
        user.is_staff = is_staff
        user.user_permissions.add(Permission.objects.get(name="Can change article"))
        user.save()
        return user

    def test_non_staff_with_change_permission_cannot_post_edit(self):
        self.client.force_login(self._make_user("notstaff", is_staff=False))
        response = self.client.post(
            self.article.get_absolute_url(), {"title": "Hacked title"}
        )
        self.assertEqual(response.status_code, 403)
        self.article.refresh_from_db()
        self.assertEqual(self.article.title, "Test Article")

    def test_anonymous_cannot_post_edit(self):
        response = self.client.post(
            self.article.get_absolute_url(), {"title": "Hacked title"}
        )
        self.assertEqual(response.status_code, 403)

    def test_non_staff_cannot_use_concurrent_edit_check(self):
        self.client.force_login(self._make_user("notstaff2", is_staff=False))
        response = self.client.post(
            reverse("newsroom:article.concurrent_check"),
            {"pk": self.article.pk, "version": 0, "changed": "false"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 404)

    def test_staff_can_use_concurrent_edit_check(self):
        self.client.force_login(self._make_user("staffed", is_staff=True))
        response = self.client.post(
            reverse("newsroom:article.concurrent_check"),
            {"pk": self.article.pk, "version": 0, "changed": "false"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200)


class CategoryTest(TestCase):
    def test_category_creation(self):
        category = Category.objects.create(name="Test Category", slug="test-category")
        self.assertEqual(str(category), category.name)
        self.assertEqual(category.get_absolute_url(), f"/category/{category.slug}/")


####################################################################
# JSON API tests: /api/most-popular/ and /api/most-deeply-read/
#
# Add these imports to the top of newsroom/tests.py if not present:
#
#   from django.test import Client, TestCase, override_settings
#   from newsroom.models import MostPopular, MostDeeplyRead
#   import datetime
#   from django.urls import reverse
#   from django.utils import timezone
####################################################################


class MostReadApiMixin:
    """Shared tests for the two structurally identical endpoints.

    MostPopular and MostDeeplyRead store the same thing -- newline-separated
    "slug|title" rows in one TextField -- and differ only in the name of the
    accessor. So the API contract is identical and the tests can be too.

    Subclasses supply `model`, `url_name` and `get_list`. Deliberately not a
    TestCase subclass, so the runner doesn't collect it on its own.
    """

    model = None
    url_name = None

    def get_list(self):
        """Call the model's list accessor (named differently on each model)."""
        raise NotImplementedError

    # -- helpers ----------------------------------------------------

    def store(self, article_list):
        """Create a record holding the given raw article_list text."""
        obj = self.model()
        obj.article_list = article_list
        obj.save()
        return obj

    def get_json(self):
        response = self.client.get(reverse(self.url_name))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        return response.json()

    def setUp(self):
        self.client = Client()

    # -- accessors behave as the API assumes ------------------------

    def test_accessor_returns_none_when_no_record(self):
        """The model returns None, not [], when the cron has never run."""
        self.assertIsNone(self.get_list())

    def test_accessor_splits_rows_and_fields(self):
        self.store("slug-a|Title A\nslug-b|Title B")
        self.assertEqual(
            self.get_list(),
            [["slug-a", "Title A"], ["slug-b", "Title B"]],
        )

    # -- empty / missing data ---------------------------------------

    def test_no_record_returns_empty_list(self):
        """No MostPopular/MostDeeplyRead row at all -> 200 with an empty list.

        Note this is indistinguishable from a genuinely empty list. See the
        `generated` suggestion in the notes if consumers need to tell them
        apart.
        """
        data = self.get_json()
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["articles"], [])

    def test_record_with_empty_article_list(self):
        """A saved-but-empty record.

        "".split("\\n") is [""], so the accessor returns [[""]] -- one row of
        one empty string, not []. This is what makes get_most_popular_html()
        fall into its bare `except` (MostPopular only; the MostDeeplyRead
        version guards with len(article) >= 2). The API must filter it.
        """
        self.store("")
        self.assertEqual(self.get_list(), [[""]])
        data = self.get_json()
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["articles"], [])

    # -- happy path -------------------------------------------------

    def test_returns_stored_articles_in_order(self):
        """Rank order is the stored order and must be preserved."""
        self.store("slug-a|Title A\nslug-b|Title B\nslug-c|Title C")
        data = self.get_json()
        self.assertEqual(data["count"], 3)
        self.assertEqual(
            [a["slug"] for a in data["articles"]],
            ["slug-a", "slug-b", "slug-c"],
        )
        self.assertEqual(
            [a["title"] for a in data["articles"]],
            ["Title A", "Title B", "Title C"],
        )

    def test_urls_are_absolute_and_match_reverse(self):
        self.store("slug-a|Title A")
        article = self.get_json()["articles"][0]
        expected_path = reverse("newsroom:article.detail", args=["slug-a"])
        self.assertEqual(article["url"], "http://testserver" + expected_path)
        self.assertTrue(article["url"].startswith("http://"))

    def test_keys_are_exactly_as_documented(self):
        """Guard against accidentally widening or narrowing the payload."""
        self.store("slug-a|Title A")
        data = self.get_json()
        self.assertEqual(set(data.keys()), {"count", "articles"})
        self.assertEqual(set(data["articles"][0].keys()), {"slug", "title", "url"})

    # -- malformed rows ---------------------------------------------

    def test_trailing_newline_does_not_produce_empty_entry(self):
        """The management commands use "\\n".join, but a stray trailing
        newline (hand-edited via admin, say) yields a final [''] row."""
        self.store("slug-a|Title A\n")
        self.assertEqual(self.get_list(), [["slug-a", "Title A"], [""]])
        data = self.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["articles"][0]["slug"], "slug-a")

    def test_row_without_pipe_is_skipped(self):
        """A row with no separator has no title; reverse() would still build
        a URL, so it must be dropped explicitly rather than emitted."""
        self.store("slug-a|Title A\nbroken-row-no-pipe\nslug-b|Title B")
        data = self.get_json()
        self.assertEqual(data["count"], 2)
        self.assertEqual([a["slug"] for a in data["articles"]], ["slug-a", "slug-b"])

    def test_blank_slug_is_skipped(self):
        self.store("|Title with no slug\nslug-b|Title B")
        data = self.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["articles"][0]["slug"], "slug-b")

    def test_blank_title_is_skipped(self):
        self.store("slug-a|\nslug-b|Title B")
        data = self.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["articles"][0]["slug"], "slug-b")

    def test_pipe_in_title_is_preserved(self):
        """item.split("|") splits on every pipe, so a title containing one
        arrives as 3+ parts. The API rejoins; get_*_html() truncates."""
        self.store("slug-a|Cape Town | Water crisis")
        self.assertEqual(self.get_list(), [["slug-a", "Cape Town ", " Water crisis"]])
        data = self.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["articles"][0]["title"], "Cape Town | Water crisis")

    def test_whitespace_is_stripped(self):
        self.store("  slug-a  |  Title A  ")
        article = self.get_json()["articles"][0]
        self.assertEqual(article["slug"], "slug-a")
        self.assertEqual(article["title"], "Title A")

    def test_windows_line_endings_are_not_silently_accepted(self):
        r"""Documents current behaviour: the accessor splits on "\n" only, so
        a \r\n-delimited list leaves \r glued to the previous title. The strip()
        in the API removes it. If this ever regresses, titles will end in \r."""
        self.store("slug-a|Title A\r\nslug-b|Title B")
        data = self.get_json()
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["articles"][0]["title"], "Title A")

    # -- which record is served -------------------------------------

    def test_latest_record_wins(self):
        """Both accessors use .latest("modified"). Every cron run inserts a
        new row rather than updating, so the table grows and only the newest
        row should ever be served."""
        old = self.store("old-slug|Old title")
        new = self.store("new-slug|New title")

        # `modified` is auto_now=True, so save() would overwrite whatever we
        # set. QuerySet.update() bypasses field pre_save and lets us force an
        # unambiguous gap rather than relying on clock resolution.
        self.model.objects.filter(pk=old.pk).update(
            modified=timezone.now() - datetime.timedelta(days=2)
        )
        self.model.objects.filter(pk=new.pk).update(modified=timezone.now())

        data = self.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["articles"][0]["slug"], "new-slug")

    def test_older_records_are_not_merged_in(self):
        old = self.store("a|A\nb|B\nc|C")
        new = self.store("d|D")
        self.model.objects.filter(pk=old.pk).update(
            modified=timezone.now() - datetime.timedelta(days=2)
        )
        self.assertEqual(self.model.objects.count(), 2)
        self.assertEqual(self.get_json()["count"], 1)

    # -- access control ---------------------------------------------

    def test_anonymous_access_is_allowed(self):
        """The point of the endpoint: no auth, no redirect to a login page."""
        self.store("slug-a|Title A")
        response = self.client.get(reverse(self.url_name))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Location", response)

    def test_authenticated_response_is_identical(self):
        """Nothing is user-specific, which is why plain cache_page is safe
        here instead of the site's cache_except_staff wrapper."""
        self.store("slug-a|Title A")
        anonymous = self.get_json()

        User.objects.create_user(
            username="staffer",
            password="pw",
            email="s@example.com",
            is_staff=True,
        )
        self.client.login(username="staffer", password="pw")
        self.assertEqual(self.get_json(), anonymous)

    def test_head_is_allowed(self):
        self.store("slug-a|Title A")
        response = self.client.head(reverse(self.url_name))
        self.assertEqual(response.status_code, 200)

    # -- staleness --------------------------------------------------

    def test_slug_of_deleted_article_is_still_returned(self):
        """Documents a real limitation rather than asserting desired
        behaviour: the stored list is a snapshot of slugs and titles, never
        re-validated against Article. If an article is deleted or unpublished
        after the cron ran, the endpoint keeps advertising it and the URL
        404s. Change this test if you add a published-articles filter.
        """
        self.store("no-such-article|Vanished")
        data = self.get_json()
        self.assertEqual(data["count"], 1)
        detail = self.client.get(data["articles"][0]["url"])
        self.assertEqual(detail.status_code, 404)


# `cache_page` is applied in urls.py, and the project's default cache is a
# FileBasedCache in /var/tmp/django_cache with KEY_PREFIX "gu" -- a real
# directory that persists between test runs. Without this override, a response
# cached by one test is served to the next (and to tomorrow's run), and every
# test above that changes the stored list then re-requests the URL fails
# confusingly. DummyCache makes cache_page a no-op.
DISABLE_CACHE = override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)


@DISABLE_CACHE
class MostPopularApiTest(MostReadApiMixin, TestCase):
    model = MostPopular
    url_name = "newsroom:api.most_popular"

    def get_list(self):
        return MostPopular.get_most_popular_list()

    def test_endpoint_path(self):
        self.assertEqual(reverse(self.url_name), "/api/most-popular/")


@DISABLE_CACHE
class MostDeeplyReadApiTest(MostReadApiMixin, TestCase):
    model = MostDeeplyRead
    url_name = "newsroom:api.most_deeply_read"

    def get_list(self):
        # Note the shorter, inconsistent accessor name on this model.
        return MostDeeplyRead.get_list()

    def test_endpoint_path(self):
        self.assertEqual(reverse(self.url_name), "/api/most-deeply-read/")


@DISABLE_CACHE
class MostReadApiIntegrationTest(TestCase):
    """One end-to-end check that a URL built by the API actually resolves to a
    live article page, and that the two endpoints stay independent."""

    @classmethod
    def setUpTestData(cls):
        category = Category()
        category.name = "News"
        category.slug = "news"
        category.save()

        article = Article()
        article.title = "Cape Town water crisis deepens"
        article.body = "<p>Test body.</p>"
        article.slug = "cape-town-water-crisis_9999"
        article.category = category
        article.save()
        article.publish_now()
        cls.article = article

    def setUp(self):
        self.client = Client()

    def test_url_resolves_to_the_real_article(self):
        popular = MostPopular()
        popular.article_list = self.article.slug + "|" + self.article.title
        popular.save()

        data = self.client.get(reverse("newsroom:api.most_popular")).json()
        self.assertEqual(data["count"], 1)

        entry = data["articles"][0]
        self.assertEqual(entry["slug"], self.article.slug)
        self.assertEqual(entry["title"], self.article.title)

        detail = self.client.get(entry["url"])
        self.assertEqual(detail.status_code, 200)

    def test_endpoints_read_separate_tables(self):
        popular = MostPopular()
        popular.article_list = "popular-slug|Popular"
        popular.save()

        deeply = MostDeeplyRead()
        deeply.article_list = "deep-slug|Deep"
        deeply.save()

        popular_data = self.client.get(reverse("newsroom:api.most_popular")).json()
        deep_data = self.client.get(reverse("newsroom:api.most_deeply_read")).json()

        self.assertEqual(popular_data["articles"][0]["slug"], "popular-slug")
        self.assertEqual(deep_data["articles"][0]["slug"], "deep-slug")

    def test_populating_one_does_not_populate_the_other(self):
        popular = MostPopular()
        popular.article_list = "popular-slug|Popular"
        popular.save()

        deep_data = self.client.get(reverse("newsroom:api.most_deeply_read")).json()
        self.assertEqual(deep_data["count"], 0)


@DISABLE_CACHE
class ArticlesByMonthApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        category = Category()
        category.name = "News"
        category.slug = "news"
        category.save()
        tz = timezone.get_current_timezone()

        def make(slug, published):
            article = Article()
            article.title = slug
            article.body = "<p>Test body.</p>"
            article.slug = slug
            article.category = category
            article.published = published
            article.save()
            return article

        cls.second = make(
            "march-second", datetime.datetime(2025, 3, 20, 9, 0, tzinfo=tz)
        )
        cls.first = make(
            "march-first", datetime.datetime(2025, 3, 1, 0, 30, tzinfo=tz)
        )
        make("april", datetime.datetime(2025, 4, 1, 0, 0, tzinfo=tz))
        make("february", datetime.datetime(2025, 2, 28, 23, 59, tzinfo=tz))
        make("unpublished", None)
        make("scheduled", timezone.now() + datetime.timedelta(days=60))

    def get(self, year, month):
        return self.client.get(
            reverse("newsroom:api.articles_by_month", args=[year, month])
        )

    def test_endpoint_path(self):
        self.assertEqual(
            reverse("newsroom:api.articles_by_month", args=[2025, 3]),
            "/api/articles/2025/3/",
        )

    def test_returns_only_that_month_oldest_first(self):
        data = self.get(2025, 3).json()
        self.assertEqual(data["count"], 2)
        self.assertEqual(
            [a["pk"] for a in data["articles"]], [self.first.pk, self.second.pk]
        )
        entry = data["articles"][0]
        self.assertEqual(set(entry), {"pk", "url", "published"})
        self.assertTrue(entry["url"].endswith(self.first.get_absolute_url()))
        self.assertEqual(
            datetime.datetime.fromisoformat(entry["published"]), self.first.published
        )

    def test_excludes_unpublished_and_scheduled(self):
        future = timezone.localtime(timezone.now() + datetime.timedelta(days=60))
        data = self.get(future.year, future.month).json()
        self.assertEqual(data["count"], 0)

    def test_empty_month(self):
        self.assertEqual(self.get(1999, 1).json(), {"count": 0, "articles": []})

    def test_invalid_month(self):
        self.assertEqual(self.get(2025, 13).status_code, 400)
        self.assertEqual(self.get(2025, 0).status_code, 400)


class YouTubeIdTest(TestCase):
    def test_extract_from_the_urls_editors_paste(self):
        cases = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://www.youtube.com/watch?app=desktop&v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://youtu.be/dQw4w9WgXcQ?t=42", "dQw4w9WgXcQ"),
            ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://www.youtube.com/live/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("  dQw4w9WgXcQ  ", "dQw4w9WgXcQ"),
        ]
        for value, expected in cases:
            self.assertEqual(extract_youtube_id(value), expected, value)

    def test_rejects_what_is_not_a_video(self):
        for value in ["", None, "https://www.youtube.com/@GroundUpNews", "abc"]:
            self.assertIsNone(extract_youtube_id(value))

    def test_save_normalises_a_pasted_url(self):
        video = Video.objects.create(
            title="Pasted URL",
            slug="pasted-url",
            youtube_id="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )
        video.refresh_from_db()
        self.assertEqual(video.youtube_id, "dQw4w9WgXcQ")


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)
class VideoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        # The categories in the design ship as a data migration.
        cls.explainers = VideoCategory.objects.get(slug="explainer")
        cls.documentaries = VideoCategory.objects.get(slug="feature")
        cls.topic = Topic.objects.create(name="Pyramid schemes", slug="pyramid-schemes")

        cls.newest = Video.objects.create(
            title="How to avoid pyramid schemes",
            slug="how-to-avoid-pyramid-schemes",
            youtube_id="dQw4w9WgXcQ",
            category=cls.explainers,
            summary="Thousands of South Africans have lost money.",
            duration="9:42",
            byline="GroundUp Video Team",
            published=timezone.now() - datetime.timedelta(days=1),
        )
        cls.newest.topics.add(cls.topic)
        VideoChapter.objects.create(
            video=cls.newest, timecode="2:41", description="How the payouts work"
        )

        cls.older = Video.objects.create(
            title="Municipal debt explained",
            slug="municipal-debt-explained",
            youtube_id="5RI7cF6A-8Q",
            category=cls.documentaries,
            duration="7:15",
            published=timezone.now() - datetime.timedelta(days=30),
        )

        cls.middle = Video.objects.create(
            title="What the grant increase buys",
            slug="what-the-grant-increase-buys",
            youtube_id="KXsqwgXEifE",
            published=timezone.now() - datetime.timedelta(days=2),
        )

        cls.unpublished = Video.objects.create(
            title="Not ready yet",
            slug="not-ready-yet",
            youtube_id="aaaaaaaaaaa",
        )

    def test_the_grid_holds_every_published_video(self):
        listed = Video.objects.list_view()
        self.assertIn(self.newest, listed)
        self.assertIn(self.middle, listed)
        self.assertIn(self.older, listed)
        self.assertNotIn(self.unpublished, listed)

    def test_duration_conversions(self):
        self.assertEqual(self.newest.duration_seconds(), 582)
        self.assertEqual(self.newest.duration_iso(), "PT0H9M42S")
        self.assertEqual(self.newest.watch_time(), "10 min watch")
        self.assertIsNone(self.unpublished.duration_seconds())
        self.assertEqual(self.unpublished.duration_iso(), "")
        self.assertEqual(self.unpublished.watch_time(), "")

    def test_chapter_seconds(self):
        self.assertEqual(self.newest.chapters.first().seconds(), 161)

    def test_urls_and_thumbnails(self):
        self.assertEqual(
            self.newest.watch_url(), "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        # A video uploaded as a Short is still just a video.
        self.assertEqual(
            self.middle.watch_url(), "https://www.youtube.com/watch?v=KXsqwgXEifE"
        )
        self.assertIn("maxresdefault", self.newest.thumbnail_url())
        self.assertIn("maxresdefault", self.middle.thumbnail_url())
        self.assertIn("hqdefault", self.newest.fallback_thumbnail_url())

    def test_byline_falls_back_to_the_authors_then_the_video_team(self):
        self.assertEqual(self.older.get_byline(), "GroundUp Video Team")
        first = Author.objects.create(
            first_names="Barbara", last_name="Maregele", email="b@example.com"
        )
        second = Author.objects.create(
            first_names="Ashraf", last_name="Nkosi", email="a@example.com"
        )
        self.older.authors.set([first, second])
        self.assertEqual(self.older.get_byline(), "{}, {}".format(first, second))
        self.older.byline = "GroundUp Video Team"
        self.assertEqual(self.older.get_byline(), "GroundUp Video Team")

    def test_list_page(self):
        response = self.client.get(reverse("newsroom:video.list"))
        self.assertEqual(response.status_code, 200)
        # The newest video is the hero; the rest fill the grid.
        self.assertEqual(response.context["hero"], self.newest)
        self.assertEqual(list(response.context["videos"]), [self.middle, self.older])
        self.assertContains(response, "What the grant increase buys")
        self.assertContains(response, "Municipal debt explained")
        self.assertNotContains(response, "Not ready yet")

    def test_promoted_video_becomes_the_hero(self):
        self.older.promote = True
        self.older.save()
        response = self.client.get(reverse("newsroom:video.list"))
        self.assertEqual(response.context["hero"], self.older)

    def test_category_page_filters(self):
        response = self.client.get(reverse("newsroom:video.category", args=["feature"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["hero"], self.older)
        self.assertEqual(list(response.context["videos"]), [])
        self.assertContains(response, "Feature")

    def test_detail_page(self):
        response = self.client.get(self.newest.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "How to avoid pyramid schemes")
        self.assertContains(response, "GroundUp Video Team")
        self.assertContains(response, "How the payouts work")
        self.assertContains(response, "Pyramid schemes")
        # Nothing is requested from YouTube until a reader clicks play.
        self.assertNotContains(response, "<iframe")
        self.assertContains(response, "youtube-nocookie.com/embed/dQw4w9WgXcQ")

    def test_unpublished_video_is_hidden_from_readers(self):
        response = self.client.get(self.unpublished.get_absolute_url())
        self.assertEqual(response.status_code, 404)

    def test_structured_data_and_meta(self):
        response = self.client.get(self.newest.get_absolute_url())
        html = response.content.decode()
        self.assertIn('"@type": "VideoObject"', html)
        self.assertIn('"duration": "PT0H9M42S"', html)
        self.assertIn('"embedUrl": "https://www.youtube-nocookie.com/embed/', html)
        self.assertIn('"contentUrl": "https://www.youtube.com/watch?v=', html)
        self.assertIn('"publisher"', html)
        # Chapters become Clips, which is what Google reads for key moments.
        self.assertIn('"@type": "Clip"', html)
        self.assertIn('"startOffset": 161', html)
        # The licence is stated in the structured data as well as on the page.
        self.assertIn('"license": "https://groundup.org.za/licencing/detail/2/"', html)
        self.assertContains(response, 'name="twitter:card" content="player"')
        self.assertContains(response, 'property="og:type" content="video.other"')
        summary = "Thousands of South Africans have lost money."
        # base.html breaks the plain description tag over two lines.
        self.assertRegex(html, r'name="description"\s+content="' + re.escape(summary))
        self.assertIn('property="og:description" content="' + summary + '"', html)
        self.assertIn('name="twitter:description" content="' + summary + '"', html)
        self.assertIn('"description": "' + summary + '"', html)

    def test_list_page_structured_data_and_feed(self):
        response = self.client.get(reverse("newsroom:video.list"))
        html = response.content.decode()
        self.assertIn('"@type": "ItemList"', html)
        # Hero first, then the grid.
        self.assertLess(
            html.index("how-to-avoid-pyramid-schemes"),
            html.index("municipal-debt-explained"),
        )
        self.assertContains(response, reverse("newsroom:video.rss"))

    def test_rss_feed(self):
        response = self.client.get(reverse("newsroom:video.rss"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "How to avoid pyramid schemes")
        self.assertNotContains(response, "Not ready yet")

    def test_videos_are_searchable(self):
        response = self.client.get(
            reverse("newsroom:advanced.search"),
            {"adv_search": "pyramid", "search_type": "video"},
        )
        self.assertEqual(response.status_code, 200)
        results = list(response.context["page"].object_list)
        self.assertEqual([video.pk for video in results], [self.newest.pk])
        self.assertContains(response, "VIDEO")
        self.assertContains(response, self.newest.get_absolute_url())

    def test_search_finds_videos_by_chapter_and_topic(self):
        for term in ["payouts", "Pyramid schemes"]:
            response = self.client.get(
                reverse("newsroom:advanced.search"),
                {"adv_search": term, "search_type": "video"},
            )
            results = list(response.context["page"].object_list)
            self.assertEqual([v.pk for v in results], [self.newest.pk], term)

    def test_search_skips_unpublished_videos(self):
        response = self.client.get(
            reverse("newsroom:advanced.search"),
            {"adv_search": "ready", "search_type": "video"},
        )
        self.assertEqual(list(response.context["page"].object_list), [])

    def test_search_everything_includes_videos_and_articles(self):
        news = Category.objects.create(name="News", slug="news")
        Article.objects.create(
            title="Pyramid scheme collapse leaves hundreds out of pocket",
            slug="pyramid-scheme-collapse",
            category=news,
            published=timezone.now(),
        )
        response = self.client.get(
            reverse("newsroom:advanced.search"),
            {"adv_search": "pyramid", "search_type": "both"},
        )
        types = {
            item.obj_type if hasattr(item, "obj_type") else item["obj_type"]
            for item in response.context["page"].object_list
        }
        self.assertEqual(types, {0, 2})

    def add_home_articles(self):
        Category.objects.create(name="News", slug="news")
        for number in range(6):
            Article.objects.create(
                title="Article {}".format(number),
                slug="article-{}".format(number),
                category=Category.objects.get(name="News"),
                published=timezone.now() - datetime.timedelta(days=number),
            )

    def test_the_home_page_has_no_videos_block_until_one_is_placed(self):
        self.add_home_articles()
        response = self.client.get(reverse("newsroom:home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("home_videos", response.context)
        self.assertNotIn('class="gu-video-block"', main_markup(response))

    def test_a_videos_block_placed_in_a_home_group_renders(self):
        # _Videos is an ordinary block: an editor adds it to a Home group in the
        # admin, like _Featured_Photos or _Popular.
        self.add_home_articles()
        block = Block.objects.create(name="_Videos")
        group = BlockGroup_Group.objects.create(name="Home_2")
        BlockGroup.objects.create(block=block, group=group, position=1)

        response = self.client.get(reverse("newsroom:home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["home_videos"]),
            [self.newest, self.middle, self.older],
        )
        markup = main_markup(response)
        self.assertIn('class="gu-video-block"', markup)
        self.assertIn("All videos", markup)
        # It sits in the same wrapper as every other block.
        self.assertIn('class="home__article__block"', markup)
        self.assertIn('class="sidebar-block"', markup)

    def test_video_blocks_have_independent_titles_counts_and_positions(self):
        self.add_home_articles()
        for group_name, title, count in [
            ("Home_Top", "Watch the latest", 1),
            ("Home_2", "More from GroundUp", 2),
            ("Home_Bottom", "At the end", 1),
        ]:
            block = Block.objects.create(
                name=title,
                block_type="videos",
                custom_title=title,
                num_articles=count,
            )
            group = BlockGroup_Group.objects.create(name=group_name)
            BlockGroup.objects.create(block=block, group=group, position=1)
        response = self.client.get(reverse("newsroom:home"))
        markup = main_markup(response)
        self.assertLess(markup.index("Watch the latest"), markup.index("Article 0"))
        self.assertLess(markup.index("Article 1"), markup.index("More from GroundUp"))
        self.assertLess(markup.index("More from GroundUp"), markup.index("Article 2"))
        self.assertLess(markup.index("Article 5"), markup.index("At the end"))
        for key, count in [("topblocks", 1), ("home_2", 2), ("bottomblocks", 1)]:
            self.assertEqual(len(response.context[key][0].videos), count)
        self.assertNotIn("Not ready yet", markup)

    def test_video_block_display_options(self):
        from django.template.loader import render_to_string

        block = Block.objects.create(name="Compact videos", block_type="videos")

        def markup():
            return render_to_string(
                "newsroom/video_home_block.html",
                {
                    "video_block": block,
                    "home_videos": [self.newest, self.older],
                },
            )

        html = markup()
        self.assertNotIn("GroundUp in focus", html)
        self.assertNotIn("gu-video-block__card--lead", html)
        self.assertNotIn("<time", html)
        self.assertNotIn("gu-video-block__summary", html)
        self.assertIn("gu-video-duration", html)
        self.assertIn("gu-video-block__category", html)
        block.video_featured = block.video_dates = block.video_summaries = True
        block.video_categories = block.video_durations = False
        block.save()
        block.refresh_from_db()
        html = markup()
        self.assertEqual(html.count("gu-video-block__card--lead"), 1)
        self.assertEqual(html.count("<time"), 2)
        self.assertIn("gu-video-block__summary", html)
        self.assertNotIn("gu-video-block__category", html)
        self.assertNotIn("gu-video-duration", html)

    def test_empty_video_block_has_no_heading_or_cards(self):
        from newsroom.views import get_blocks_in_context
        from django.template.loader import render_to_string

        block = Block.objects.create(
            name="Empty videos", block_type="videos", num_articles=0
        )
        group = BlockGroup_Group.objects.create(name="Home_Top")
        BlockGroup.objects.create(block=block, group=group, position=1)
        context = get_blocks_in_context({}, "Home_Top")
        markup = render_to_string("blocks/blocks.html", context)
        self.assertNotIn('class="gu-video-block"', markup)

    def test_only_one_video_is_pinned_to_the_home_page(self):
        self.older.pin_to_home = True
        self.older.save()
        self.middle.pin_to_home = True
        self.middle.save()
        self.older.refresh_from_db()
        self.assertFalse(self.older.pin_to_home)
        self.assertEqual(Video.objects.pinned_to_home(), self.middle)

    def test_the_home_page_has_no_pinned_video_until_one_is_pinned(self):
        self.add_home_articles()
        response = self.client.get(reverse("newsroom:home"))
        self.assertIsNone(response.context.get("pinned_video"))
        self.assertNotIn("gu-home-pinned-video", main_markup(response))

    def test_a_pinned_video_sits_at_the_top_of_the_home_page(self):
        self.add_home_articles()
        block = Block.objects.create(
            name="Watch the latest",
            block_type="videos",
            custom_title="Watch the latest",
        )
        group = BlockGroup_Group.objects.create(name="Home_Top")
        BlockGroup.objects.create(block=block, group=group, position=1)
        self.older.pin_to_home = True
        self.older.save()

        response = self.client.get(reverse("newsroom:home"))
        self.assertEqual(response.context["pinned_video"], self.older)
        markup = main_markup(response)
        self.assertIn("gu-home-pinned-video", markup)
        self.assertLess(
            markup.index("Municipal debt explained"), markup.index("Watch the latest")
        )
        self.assertLess(markup.index("Watch the latest"), markup.index("Article 0"))
        # It isn't repeated in the videos rail
        self.assertEqual(
            response.context["topblocks"][0].videos, [self.newest, self.middle]
        )
        self.assertEqual(markup.count("Municipal debt explained"), 1)

    def test_a_pinned_video_waits_until_it_is_published(self):
        self.add_home_articles()
        self.unpublished.pin_to_home = True
        self.unpublished.save()
        response = self.client.get(reverse("newsroom:home"))
        self.assertIsNone(response.context.get("pinned_video"))
        self.assertNotIn("Not ready yet", main_markup(response))


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)
class VideoEditingTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = VideoCategory.objects.get(slug="explainer")
        cls.video = Video.objects.create(
            title="Municipal debt explained",
            slug="municipal-debt-explained",
            youtube_id="5RI7cF6A-8Q",
            published=timezone.now(),
        )
        editor = User.objects.create_user("editor", "editor@example.com", "abcde")
        editor.is_staff = True
        for name in ["Can add video", "Can change video", "Can delete video"]:
            editor.user_permissions.add(Permission.objects.get(name=name))
        editor.save()
        User.objects.create_user("reader", "reader@example.com", "abcde")

    def test_adding_a_video_needs_permission(self):
        url = reverse("newsroom:video.add")
        self.assertEqual(self.client.get(url).status_code, 302)

        # Signed in but without the permission: forbidden, not a login redirect.
        self.client.login(username="reader", password="abcde")
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.login(username="editor", password="abcde")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_editing_and_managing_need_permission(self):
        for url in [
            reverse("newsroom:video.update", args=[self.video.slug]),
            reverse("newsroom:video.manage"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 302)
            self.client.login(username="editor", password="abcde")
            self.assertEqual(self.client.get(url).status_code, 200)
            self.client.logout()

    def test_an_editor_can_add_a_video_with_chapters(self):
        self.client.login(username="editor", password="abcde")
        published = timezone.now().strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(
            reverse("newsroom:video.add"),
            {
                "title": "How to avoid pyramid schemes",
                "slug": "how-to-avoid-pyramid-schemes",
                # Pasted straight from the browser's address bar.
                "youtube_id": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "duration": "9:42",
                "category": self.category.pk,
                "summary": "Thousands of South Africans have lost money.",
                "body": "",
                "credits": "",
                "byline": "GroundUp Video Team",
                "thumbnail": "",
                "thumbnail_alt": "",
                "published": published,
                "include_on_home": "on",
                "chapters-TOTAL_FORMS": "2",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                **NO_CONTRIBUTORS,
                "chapters-0-timecode": "0:00",
                "chapters-0-description": "Why the schemes spread so fast",
                "chapters-1-timecode": "2:41",
                "chapters-1-description": "How the payouts actually work",
            },
        )
        self.assertEqual(response.status_code, 302)
        video = Video.objects.get(slug="how-to-avoid-pyramid-schemes")
        self.assertEqual(video.youtube_id, "dQw4w9WgXcQ")
        self.assertEqual(video.duration, "9:42")
        self.assertEqual(
            [chapter.timecode for chapter in video.chapters.all()], ["0:00", "2:41"]
        )

    def test_failed_credit_save_rolls_back_video_and_chapters(self):
        from unittest.mock import patch

        self.client.login(username="editor", password="abcde")
        with patch(
            "newsroom.forms.VideoContributorFormSet.save",
            side_effect=RuntimeError("Save failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("newsroom:video.add"),
                    {
                        "title": "Rolled back",
                        "slug": "rolled-back",
                        "youtube_id": "dQw4w9WgXcQ",
                        "chapters-TOTAL_FORMS": "1",
                        "chapters-INITIAL_FORMS": "0",
                        "chapters-0-timecode": "0:00",
                        "chapters-0-description": "Opening",
                        **NO_CONTRIBUTORS,
                    },
                )
        self.assertFalse(Video.objects.filter(slug="rolled-back").exists())
        self.assertFalse(VideoChapter.objects.filter(description="Opening").exists())

    def test_a_bad_url_or_duration_is_rejected(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.add"),
            {
                "title": "Nope",
                "slug": "nope",
                "youtube_id": "https://vimeo.com/12345",
                "duration": "nine minutes",
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                **NO_CONTRIBUTORS,
            },
        )
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIn("youtube_id", form.errors)
        self.assertIn("duration", form.errors)
        self.assertFalse(Video.objects.filter(slug="nope").exists())

    def test_an_editor_can_preview_an_unpublished_video(self):
        draft = Video.objects.create(
            title="Not ready yet", slug="not-ready-yet", youtube_id="aaaaaaaaaaa"
        )
        self.assertEqual(self.client.get(draft.get_absolute_url()).status_code, 404)
        self.client.login(username="editor", password="abcde")
        response = self.client.get(draft.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not published")


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)
class VideoContributorTest(TestCase):
    """Videos are made by teams, so the credits are rows rather than the five
    author slots an article gets."""

    @classmethod
    def setUpTestData(cls):
        cls.video = Video.objects.create(
            title="Municipal debt explained",
            slug="municipal-debt-explained",
            youtube_id="5RI7cF6A-8Q",
            published=timezone.now(),
        )
        cls.reporter = Author.objects.create(
            first_names="Barbara", last_name="Maregele", email="b@example.com"
        )
        cls.camera = Author.objects.create(
            first_names="Ashraf", last_name="Hendricks", email="a@example.com"
        )
        cls.second_camera = Author.objects.create(
            first_names="Masixole", last_name="Feni", email="m@example.com"
        )
        editor = User.objects.create_user("editor", "editor@example.com", "abcde")
        editor.is_staff = True
        for name in ["Can add video", "Can change video"]:
            editor.user_permissions.add(Permission.objects.get(name=name))
        editor.save()

    def add_credits(self):
        VideoContributor.objects.create(
            video=self.video, author=self.camera, roles="camera"
        )
        VideoContributor.objects.create(
            video=self.video,
            author=self.second_camera,
            roles="camera",
            note="second camera",
            position=110,
        )
        VideoContributor.objects.create(
            video=self.video, author=self.reporter, roles="reporting"
        )

    def test_credits_are_grouped_by_role_in_the_order_the_roles_are_declared(self):
        self.add_credits()
        self.assertEqual(
            self.video.credits_by_role(),
            [
                {"role": "Reporting", "people": ["Barbara Maregele"]},
                {
                    "role": "Camera",
                    "people": ["Ashraf Hendricks", "Masixole Feni (second camera)"],
                },
            ],
        )

    def test_the_byline_falls_back_to_whoever_reported(self):
        self.add_credits()
        self.assertEqual(self.video.get_byline(), "Barbara Maregele")
        # An author or a typed byline still wins.
        self.video.authors.add(self.camera)
        self.assertEqual(self.video.get_byline(), "Ashraf Hendricks")
        self.video.byline = "GroundUp Video Team"
        self.assertEqual(self.video.get_byline(), "GroundUp Video Team")

    def test_the_credits_are_on_the_page(self):
        self.add_credits()
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        self.assertIn("gu-video-credits", markup)
        self.assertIn("<dt>Camera</dt>", markup)
        self.assertIn("Masixole Feni (second camera)", markup)
        self.assertIn("By Barbara Maregele", markup)

    def test_a_person_is_credited_once_on_a_video(self):
        VideoContributor.objects.create(
            video=self.video, author=self.camera, roles="camera"
        )
        with self.assertRaises(IntegrityError):
            VideoContributor.objects.create(
                video=self.video, author=self.camera, roles="editing"
            )

    def test_one_person_can_be_credited_with_several_jobs(self):
        credit = VideoContributor.objects.create(
            video=self.video,
            author=self.camera,
            # Out of order, and with a duplicate, as a form can hand it over.
            roles="editing,camera,editing",
        )
        credit.refresh_from_db()
        self.assertEqual(credit.role_list(), ["camera", "editing"])
        self.assertEqual(credit.roles_display(), "Camera, Video editing")
        VideoContributor.objects.create(
            video=self.video,
            author=self.reporter,
            roles="reporting,story_editing",
            position=90,
        )
        self.assertEqual(
            self.video.credits_by_role(),
            [
                {"role": "Reporting", "people": ["Barbara Maregele"]},
                {"role": "Story editing", "people": ["Barbara Maregele"]},
                {"role": "Camera", "people": ["Ashraf Hendricks"]},
                {"role": "Video editing", "people": ["Ashraf Hendricks"]},
            ],
        )

    def test_the_form_takes_several_jobs_for_one_person(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": self.video.title,
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                "contributors-TOTAL_FORMS": "1",
                "contributors-INITIAL_FORMS": "0",
                "contributors-MIN_NUM_FORMS": "0",
                "contributors-MAX_NUM_FORMS": "1000",
                "contributors-0-author": str(self.camera.pk),
                "contributors-0-roles": ["editing", "camera"],
                "contributors-0-note": "",
                "contributors-0-position": "100",
            },
        )
        self.assertEqual(response.status_code, 302)
        credit = self.video.contributors.get()
        self.assertEqual(credit.role_list(), ["camera", "editing"])

    def test_an_editor_can_add_contributors_through_the_form(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": self.video.title,
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                "contributors-TOTAL_FORMS": "3",
                "contributors-INITIAL_FORMS": "0",
                "contributors-MIN_NUM_FORMS": "0",
                "contributors-MAX_NUM_FORMS": "1000",
                "contributors-0-author": str(self.reporter.pk),
                "contributors-0-roles": ["reporting"],
                "contributors-0-note": "",
                "contributors-0-position": "100",
                "contributors-1-author": str(self.camera.pk),
                "contributors-1-roles": ["camera"],
                "contributors-1-note": "",
                "contributors-1-position": "100",
                # Left blank: an untouched row must not become a credit.
                "contributors-2-note": "",
                "contributors-2-position": "100",
            },
        )
        self.assertEqual(
            response.status_code,
            302,
            response.context["contributor_formset"].errors if response.context else "",
        )
        self.assertEqual(
            [(c.author.last_name, c.roles) for c in self.video.contributors.all()],
            [("Maregele", "reporting"), ("Hendricks", "camera")],
        )

    def test_a_contributor_without_a_job_is_an_error(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": self.video.title,
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                "contributors-TOTAL_FORMS": "1",
                "contributors-INITIAL_FORMS": "0",
                "contributors-MIN_NUM_FORMS": "0",
                "contributors-MAX_NUM_FORMS": "1000",
                "contributors-0-author": str(self.camera.pk),
                "contributors-0-note": "",
                "contributors-0-position": "100",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("roles", response.context["contributor_formset"].errors[0])
        self.assertEqual(self.video.contributors.count(), 0)

    def test_a_contributor_without_a_name_is_an_error_and_saves_nothing(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": "A new title that must not be saved",
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                "contributors-TOTAL_FORMS": "1",
                "contributors-INITIAL_FORMS": "0",
                "contributors-MIN_NUM_FORMS": "0",
                "contributors-MAX_NUM_FORMS": "1000",
                "contributors-0-author": "",
                "contributors-0-roles": ["camera"],
                "contributors-0-note": "",
                "contributors-0-position": "100",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("author", response.context["contributor_formset"].errors[0])
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, "Municipal debt explained")
        self.assertEqual(self.video.contributors.count(), 0)

    def test_a_contributor_can_be_excluded_from_payment(self):
        self.client.login(username="editor", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": self.video.title,
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                "contributors-TOTAL_FORMS": "2",
                "contributors-INITIAL_FORMS": "0",
                "contributors-MIN_NUM_FORMS": "0",
                "contributors-MAX_NUM_FORMS": "1000",
                "contributors-0-author": str(self.reporter.pk),
                "contributors-0-roles": ["reporting"],
                "contributors-0-note": "",
                "contributors-0-position": "100",
                "contributors-1-author": str(self.camera.pk),
                "contributors-1-roles": ["camera"],
                "contributors-1-note": "",
                "contributors-1-position": "100",
                "contributors-1-no_payment": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            {c.author.last_name: c.no_payment for c in self.video.contributors.all()},
            {"Maregele": False, "Hendricks": True},
        )

    def test_the_body_is_written_with_ckeditor(self):
        self.client.login(username="editor", password="abcde")
        markup = self.client.get(reverse("newsroom:video.add")).content.decode()
        self.assertIn("cdn.ckeditor.com", markup)
        self.assertIn("ck_inline_config.js", markup)
        self.assertRegex(
            markup,
            r'<textarea[^>]*class="gu-ckeditor"[^>]*name="body"'
            r'|<textarea[^>]*name="body"[^>]*class="gu-ckeditor"',
        )

    def test_the_form_and_the_manage_list_show_what_has_been_billed(self):
        freelancer = Author.objects.create(
            first_names="Liezl",
            last_name="Human",
            email="lh@example.com",
            freelancer="f",
        )
        # Publishing the video raised the payment item; see
        # payment.models.create_video_payments.
        VideoContributor.objects.create(
            video=self.video, author=freelancer, roles="camera"
        )
        editor = User.objects.get(username="editor")
        editor.user_permissions.add(
            Permission.objects.get(codename="change_commission")
        )
        editor.save()
        self.client.login(username="editor", password="abcde")

        form = self.client.get(
            reverse("newsroom:video.update", args=[self.video.slug])
        ).content.decode()
        self.assertIn("Liezl Human", form)
        self.assertIn("Video contributor - Camera", form)

        manage = self.client.get(reverse("newsroom:video.manage"))
        self.assertEqual(manage.context["videos"][0].credit_count, 1)
        self.assertEqual(manage.context["videos"][0].payment_count, 1)
        self.assertIn("1 billed", manage.content.decode())

    def test_the_form_offers_a_payment_link_for_a_saved_contributor(self):
        self.add_credits()
        editor = User.objects.get(username="editor")
        editor.user_permissions.add(
            Permission.objects.get(codename="change_commission")
        )
        editor.save()
        self.client.login(username="editor", password="abcde")
        markup = self.client.get(
            reverse("newsroom:video.update", args=[self.video.slug])
        ).content.decode()
        self.assertIn(
            "{}?author={}&amp;video={}".format(
                reverse("payments:commissions.detail.add"),
                self.reporter.pk,
                self.video.pk,
            ),
            markup,
        )


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
)
class VideoQATest(TestCase):
    """Covers the paths editors actually use, including the admin."""

    @classmethod
    def setUpTestData(cls):
        cls.category = VideoCategory.objects.get(slug="explainer")
        cls.topic = Topic.objects.create(name="Grants", slug="grants")
        cls.news = Category.objects.create(name="News", slug="news")
        cls.article = Article.objects.create(
            title="Pyramid scheme collapse leaves hundreds out of pocket",
            slug="pyramid-scheme-collapse",
            category=cls.news,
            published=timezone.now(),
        )
        cls.video = Video.objects.create(
            title="Municipal debt explained",
            slug="municipal-debt-explained",
            youtube_id="5RI7cF6A-8Q",
            category=cls.category,
            duration="7:15",
            credits="Filmed in Makhanda, July 2026.",
            published=timezone.now(),
        )
        VideoChapter.objects.create(
            video=cls.video, timecode="1:20", description="Where the money goes"
        )
        superuser = User.objects.create_superuser("boss", "boss@example.com", "abcde")
        cls.superuser = superuser

    def admin_post(self, url, extra):
        payload = {
            "chapters-TOTAL_FORMS": "0",
            "chapters-INITIAL_FORMS": "0",
            "chapters-MIN_NUM_FORMS": "0",
            "chapters-MAX_NUM_FORMS": "1000",
            **NO_CONTRIBUTORS,
        }
        payload.update(extra)
        return self.client.post(url, payload)

    def test_admin_accepts_a_pasted_watch_url(self):
        # The field used to be 20 characters, so the widget's maxlength cut a
        # pasted URL down to "https://www.youtube.".
        self.client.force_login(self.superuser)
        response = self.admin_post(
            "/admin/newsroom/video/add/",
            {
                "title": "Pasted watch URL",
                "slug": "pasted-watch-url",
                "youtube_id": "https://www.youtube.com/watch?v=lRQ1kJJNjko",
            },
        )
        self.assertEqual(
            response.status_code,
            302,
            response.context["errors"] if response.context else "",
        )
        self.assertEqual(
            Video.objects.get(slug="pasted-watch-url").youtube_id, "lRQ1kJJNjko"
        )

    def test_admin_accepts_a_pasted_shorts_url(self):
        self.client.force_login(self.superuser)
        self.admin_post(
            "/admin/newsroom/video/add/",
            {
                "title": "Pasted short",
                "slug": "pasted-short",
                "youtube_id": "https://www.youtube.com/shorts/lRQ1kJJNjko?feature=share",
            },
        )
        self.assertEqual(
            Video.objects.get(slug="pasted-short").youtube_id, "lRQ1kJJNjko"
        )

    def test_admin_rejects_a_url_that_is_not_youtube(self):
        self.client.force_login(self.superuser)
        response = self.admin_post(
            "/admin/newsroom/video/add/",
            {
                "title": "Not YouTube",
                "slug": "not-youtube",
                "youtube_id": "https://vimeo.com/12345",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Video.objects.filter(slug="not-youtube").exists())
        self.assertContains(response, "not a YouTube URL")

    def test_field_widths_hold_a_pasted_url(self):
        field = Video._meta.get_field("youtube_id")
        self.assertGreaterEqual(field.max_length, 200)

    def test_the_admin_related_article_lookup_finds_articles(self):
        # Grappelli reads autocomplete_search_fields() off the model; without it
        # the "related articles" lookup silently returned nothing.
        self.assertTrue(hasattr(Article, "autocomplete_search_fields"))
        self.client.force_login(self.superuser)
        response = self.client.get(
            reverse("grp_autocomplete_lookup"),
            {"term": "pyramid", "app_label": "newsroom", "model_name": "article"},
        )
        self.assertEqual(response.status_code, 200)
        results = json.loads(response.content)
        self.assertIn(self.article.pk, [row["value"] for row in results])

    def test_the_admin_lookups_for_the_video_models_work(self):
        self.client.force_login(self.superuser)
        for model_name, term, expected in [
            ("video", "municipal", self.video.pk),
            ("videocategory", "explainer", self.category.pk),
            ("topic", "grants", self.topic.pk),
        ]:
            response = self.client.get(
                reverse("grp_autocomplete_lookup"),
                {"term": term, "app_label": "newsroom", "model_name": model_name},
            )
            results = json.loads(response.content)
            self.assertIn(expected, [row["value"] for row in results], model_name)

    def test_the_admin_saves_a_contributor_inline(self):
        author = Author.objects.create(
            first_names="Ashraf", last_name="Hendricks", email="a@example.com"
        )
        self.client.force_login(self.superuser)
        response = self.admin_post(
            "/admin/newsroom/video/add/",
            {
                "title": "With a camera credit",
                "slug": "with-a-camera-credit",
                "youtube_id": "lRQ1kJJNjko",
                "contributors-TOTAL_FORMS": "1",
                "contributors-INITIAL_FORMS": "0",
                "contributors-0-author": str(author.pk),
                "contributors-0-roles": ["camera"],
                "contributors-0-position": "100",
            },
        )
        self.assertEqual(response.status_code, 302)
        video = Video.objects.get(slug="with-a-camera-credit")
        self.assertEqual(
            [str(c) for c in video.contributors.all()],
            ["Ashraf Hendricks - Camera"],
        )

    def test_the_admin_edits_the_body_with_ckeditor(self):
        self.client.force_login(self.superuser)
        markup = self.client.get(
            "/admin/newsroom/video/{}/change/".format(self.video.pk)
        ).content.decode()
        self.assertIn("cdn.ckeditor.com", markup)
        self.assertIn("ck_init_admin.js", markup)
        self.assertIn("gu-ckeditor", markup)

    def test_the_admin_inline_carries_the_payment_column(self):
        author = Author.objects.create(
            first_names="Ashraf",
            last_name="Hendricks",
            email="a@example.com",
            freelancer="f",
        )
        VideoContributor.objects.create(video=self.video, author=author, roles="camera")
        self.client.force_login(self.superuser)
        markup = self.client.get(
            "/admin/newsroom/video/{}/change/".format(self.video.pk)
        ).content.decode()
        self.assertIn("no_payment", markup)
        # Publishing raised the item, so the column links to the invoice
        # rather than offering to raise one.
        self.assertIn(reverse("payments:invoice.detail", args=[author.pk, 1]), markup)

    def test_the_admin_raises_payments_when_it_publishes(self):
        from payment.models import Commission

        author = Author.objects.create(
            first_names="Masixole",
            last_name="Feni",
            email="m@example.com",
            freelancer="f",
        )
        self.client.force_login(self.superuser)
        response = self.admin_post(
            "/admin/newsroom/video/add/",
            {
                "title": "Published from the admin",
                "slug": "published-from-the-admin",
                "youtube_id": "lRQ1kJJNjko",
                "published_0": timezone.now().strftime("%Y-%m-%d"),
                "published_1": timezone.now().strftime("%H:%M:%S"),
                "contributors-TOTAL_FORMS": "1",
                "contributors-INITIAL_FORMS": "0",
                "contributors-0-author": str(author.pk),
                "contributors-0-roles": ["camera"],
                "contributors-0-position": "100",
            },
        )
        self.assertEqual(response.status_code, 302)
        video = Video.objects.get(slug="published-from-the-admin")
        item = Commission.objects.get(video=video)
        self.assertEqual(item.invoice.author, author)
        self.assertEqual(item.notes, "Camera")

    def test_the_form_video_lookup_finds_videos_including_drafts(self):
        # The payments form uses it, and a video is often paid for before it
        # is published.
        draft = Video.objects.create(
            title="Municipal debt, part two",
            slug="municipal-debt-two",
            youtube_id="lRQ1kJJNjko",
        )
        self.client.force_login(self.superuser)
        response = self.client.get(
            "/ajax_select/ajax_lookup/videos", {"term": "municipal"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, draft.title)
        self.assertContains(response, self.video.title)

    def test_the_form_article_lookup_finds_articles(self):
        self.client.force_login(self.superuser)
        response = self.client.get(
            "/ajax_select/ajax_lookup/articles", {"term": "pyramid"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pyramid scheme collapse")

    def test_the_form_accepts_a_pasted_watch_url(self):
        editor = User.objects.create_user("ed", "ed@example.com", "abcde")
        editor.is_staff = True
        for name in ["Can add video", "Can change video"]:
            editor.user_permissions.add(Permission.objects.get(name=name))
        editor.save()
        self.client.login(username="ed", password="abcde")
        response = self.client.post(
            reverse("newsroom:video.add"),
            {
                "title": "Pasted through the form",
                "slug": "pasted-through-the-form",
                "youtube_id": "https://www.youtube.com/watch?v=lRQ1kJJNjko",
                "related_articles": [str(self.article.pk)],
                "chapters-TOTAL_FORMS": "0",
                "chapters-INITIAL_FORMS": "0",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                **NO_CONTRIBUTORS,
            },
        )
        self.assertEqual(response.status_code, 302)
        video = Video.objects.get(slug="pasted-through-the-form")
        self.assertEqual(video.youtube_id, "lRQ1kJJNjko")
        self.assertEqual(list(video.related_articles.all()), [self.article])

    def test_the_form_input_has_no_truncating_maxlength(self):
        editor = User.objects.create_user("ed2", "ed2@example.com", "abcde")
        editor.is_staff = True
        editor.user_permissions.add(Permission.objects.get(name="Can add video"))
        editor.save()
        self.client.login(username="ed2", password="abcde")
        response = self.client.get(reverse("newsroom:video.add"))
        widget = re.search(
            r'<input[^>]*name="youtube_id"[^>]*>', response.content.decode()
        )
        self.assertIsNotNone(widget)
        maxlength = re.search(r'maxlength="(\d+)"', widget.group(0))
        if maxlength:
            self.assertGreaterEqual(int(maxlength.group(1)), 200)

    def test_the_timecode_and_duration_labels_carry_the_format(self):
        # Grappelli renders help_text as a tooltip icon that needs its JS, so
        # the format has to be visible in the label itself.
        self.assertEqual(
            str(VideoChapter._meta.get_field("timecode").verbose_name), "time (m:ss)"
        )
        self.assertEqual(
            str(Video._meta.get_field("duration").verbose_name), "length (m:ss)"
        )

    def test_the_embed_sends_a_referer(self):
        # Without one YouTube blocks playback with error 153, and the site sends
        # Referrer-Policy: same-origin.
        response = self.client.get(self.video.get_absolute_url())
        self.assertContains(response, "strict-origin-when-cross-origin")
        self.assertEqual(response.headers.get("Referrer-Policy"), "same-origin")

    def test_every_video_url_resolves(self):
        self.client.force_login(self.superuser)
        cases = [
            (reverse("newsroom:video.list"), 200),
            (reverse("newsroom:video.category", args=["explainer"]), 200),
            (reverse("newsroom:video.rss"), 200),
            (reverse("newsroom:video.atom"), 200),
            (reverse("newsroom:video.manage"), 200),
            (reverse("newsroom:video.add"), 200),
            (reverse("newsroom:video.update", args=[self.video.slug]), 200),
            (reverse("newsroom:video.delete", args=[self.video.slug]), 200),
            (self.video.get_absolute_url(), 200),
            ("/videos/category/nope/", 404),
            ("/videos/nope/", 404),
        ]
        for url, expected in cases:
            self.assertEqual(self.client.get(url).status_code, expected, url)

    def test_the_page_furniture_is_in_the_order_editorial_asked_for(self):
        self.video.related_articles.add(self.article)
        VideoContributor.objects.create(
            video=self.video,
            author=Author.objects.create(first_names="Ashraf", last_name="Hendricks"),
            roles="camera",
        )
        self.video.topics.add(self.topic)
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        order = [
            "gu-video-credits",
            "gu-video-section--readmore",
            "article__topics",
            "gu-video-support",
            "gu-follow",
            "gu-video-licence",
        ]
        positions = [markup.index(name) for name in order]
        self.assertEqual(positions, sorted(positions), order)

    def test_the_follow_row_says_what_it_is_for(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        self.assertIn("Follow GroundUp for more videos", markup)
        self.assertNotIn("wherever you already are", markup)

    def test_the_videos_page_intro(self):
        response = self.client.get(reverse("newsroom:video.list"))
        self.assertContains(response, "Every GroundUp video is free to watch.")
        self.assertNotContains(response, "Explainers, investigations and")

    def test_the_categories_are_the_ones_editorial_asked_for(self):
        self.assertEqual(
            list(VideoCategory.objects.values_list("name", flat=True)),
            ["Explainer", "News reel", "Roundup", "Feature"],
        )

    def test_editing_keeps_and_changes_chapters(self):
        self.client.force_login(self.superuser)
        chapter = self.video.chapters.first()
        response = self.client.post(
            reverse("newsroom:video.update", args=[self.video.slug]),
            {
                "title": self.video.title,
                "slug": self.video.slug,
                "youtube_id": self.video.youtube_id,
                "duration": "7:15",
                "chapters-TOTAL_FORMS": "2",
                "chapters-INITIAL_FORMS": "1",
                "chapters-MIN_NUM_FORMS": "0",
                "chapters-MAX_NUM_FORMS": "1000",
                **NO_CONTRIBUTORS,
                "chapters-0-id": str(chapter.pk),
                "chapters-0-timecode": "1:20",
                "chapters-0-description": "Where the money really goes",
                "chapters-1-timecode": "4:05",
                "chapters-1-description": "Who ends up paying",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            [c.description for c in self.video.chapters.all()],
            ["Where the money really goes", "Who ends up paying"],
        )

    def test_deleting_a_video(self):
        self.client.force_login(self.superuser)
        response = self.client.post(
            reverse("newsroom:video.delete", args=[self.video.slug])
        )
        self.assertRedirects(response, reverse("newsroom:video.list"))
        self.assertFalse(Video.objects.filter(slug="municipal-debt-explained").exists())

    def test_a_video_with_nothing_but_a_title_renders_everywhere(self):
        bare = Video.objects.create(
            title="Bare minimum",
            slug="bare-minimum",
            youtube_id="lRQ1kJJNjko",
            published=timezone.now(),
        )
        for url in [
            bare.get_absolute_url(),
            reverse("newsroom:video.list"),
            reverse("newsroom:home"),
            reverse("newsroom:video.rss"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_a_video_uploaded_as_a_short_is_an_ordinary_landscape_page(self):
        short = Video.objects.create(
            title="A short",
            slug="a-short",
            youtube_id="lRQ1kJJNjko",
            published=timezone.now(),
        )
        response = self.client.get(short.get_absolute_url())
        self.assertNotContains(response, "gu-video-player--short")
        self.assertNotContains(response, "youtube.com/shorts/lRQ1kJJNjko")
        self.assertContains(response, "youtube.com/watch?v=lRQ1kJJNjko")

    def test_the_video_page_reuses_the_site_article_markup(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        for css_class in [
            'class="article__title"',
            'class="article__details__date-by"',
            'class="article__image__caption"',
            'class="article__copyright gu-video-licence"',
        ]:
            self.assertIn(css_class, markup)

    def test_the_page_shares_the_way_an_article_does(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        # One button that hands over to the reader's own share sheet, as on an
        # article, rather than the old row of per-network links.
        self.assertIn('class="gu-share-btn"', markup)
        self.assertIn('data-title="Municipal debt explained"', markup)
        for gone in [
            "facebook-share",
            "twitter-share",
            "whatsapp-share",
            "email-share",
            "icon-share",
        ]:
            self.assertNotIn(gone, markup)

    def test_the_page_is_full_width_with_no_sidebar(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        self.assertIn('class="article gu-video-detail"', markup)
        self.assertNotIn("<aside", markup)
        self.assertNotIn("gu-video-aside", markup)
        self.assertNotIn("col-md-4", markup)

    def test_the_follow_row_is_below_everything(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        self.assertIn('class="gu-follow"', markup)
        for url in [
            "youtube.com/@GroundUpNews",
            "tiktok.com/@groundup_news",
            "instagram.com/groundup_news",
            "facebook.com/GroundUpNews",
        ]:
            self.assertIn(url, markup)
        # Nothing comes after it.
        self.assertLess(markup.index("gu-video-player"), markup.index("gu-follow"))
        self.assertLess(markup.index("gu-video-support"), markup.index("gu-follow"))
        for icon in ["icon-tiktok", "icon-instagram", "icon-bluesky"]:
            self.assertIn(icon, self.client.get("/").content.decode())

    def test_the_page_states_the_republication_licence(self):
        markup = main_markup(self.client.get(self.video.get_absolute_url()))
        self.assertIn("GroundUp Republication Licence Version 1.0", markup)
        self.assertIn("licencing/detail/2/", markup)
        # A video is not Creative Commons licensed, and the page must not read
        # as though it is: the only mention of it is the denial.
        self.assertIn("<b>not</b> available under a Creative Commons", markup)
        self.assertEqual(markup.count("Creative Commons"), 1)

    def test_the_index_uses_the_video_desk_markup(self):
        markup = main_markup(self.client.get(reverse("newsroom:video.list")))
        # The dark panel for the newest report, and the runtime in its CTA.
        self.assertIn('class="gu-videos-hero"', markup)
        self.assertIn("gu-videos-hero__watch", markup)
        self.assertIn("Watch · 7:15", markup)
        self.assertIn("Latest video", markup)
        # The pills are still the site's own topic-chip component.
        self.assertIn('class="article__topic article__topic--selected"', markup)
        # The heading is the page name, not the featured video's.
        self.assertIn('class="gu-videos__title">Videos</h1>', markup)
        # The old centred-list-page treatment is gone.
        self.assertNotIn("summary-list-heading", markup)
        self.assertNotIn("home__articles__article__text__title", markup)

    def test_the_featured_video_is_flagged_when_promoted(self):
        self.video.promote = True
        self.video.save()
        markup = main_markup(self.client.get(reverse("newsroom:video.list")))
        self.assertIn("Featured", markup)
        self.assertNotIn("Latest video", markup)

    def test_the_index_hero_falls_back_without_a_duration_or_summary(self):
        Video.objects.all().delete()
        bare = Video.objects.create(
            title="No frills",
            slug="no-frills",
            youtube_id="lRQ1kJJNjko",
            published=timezone.now(),
        )
        markup = main_markup(self.client.get(reverse("newsroom:video.list")))
        self.assertIn("gu-videos-hero", markup)
        self.assertIn(bare.get_absolute_url(), markup)
        # The CTA drops the runtime rather than printing a bare separator.
        self.assertIn("Watch", markup)
        self.assertNotIn("Watch ·", markup)
        self.assertNotIn("gu-video-duration", markup)


class ImageVersionTest(TestCase):
    """PNG versions: opaque PNGs get JPEG versions, transparent ones get
    256-colour PNG versions (newsroom/image_versions.py)."""

    def setUp(self):
        import shutil
        import tempfile

        from PIL import Image

        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)
        folder = os.path.join(self.media_root, "uploads", "test")
        os.makedirs(folder)
        Image.new("RGBA", (1200, 800), (200, 100, 50, 255)).save(
            os.path.join(folder, "opaque.png")
        )
        transparent = Image.new("RGBA", (1200, 800), (0, 0, 0, 0))
        transparent.paste((10, 200, 30, 255), (100, 100, 1100, 700))
        transparent.save(os.path.join(folder, "transparent.png"))
        Image.new("RGB", (1200, 800), (1, 2, 3)).save(
            os.path.join(folder, "photo.jpg")
        )

    def file_object(self, name):
        from filebrowser.base import FileObject

        return FileObject("uploads/test/" + name)

    def open_version(self, version):
        from PIL import Image

        return Image.open(os.path.join(self.media_root, version.path))

    def test_opaque_png_gets_jpeg_versions(self):
        original = self.file_object("opaque.png")
        self.assertEqual(original.version_name("large"), "opaque_large.png.jpg")
        version = original.version_generate("large")
        self.assertTrue(version.path.endswith("opaque_large.png.jpg"))
        with self.open_version(version) as im:
            self.assertEqual(im.format, "JPEG")
            self.assertEqual(im.width, 680)

    def test_transparent_png_gets_256_colour_png_versions(self):
        from newsroom.image_versions import has_transparency

        original = self.file_object("transparent.png")
        self.assertEqual(original.version_name("large"), "transparent_large.png")
        version = original.version_generate("large")
        with self.open_version(version) as im:
            self.assertEqual(im.format, "PNG")
            self.assertEqual(im.mode, "P")
            self.assertTrue(has_transparency(im))

    def test_jpeg_versions_unchanged(self):
        self.assertEqual(
            self.file_object("photo.jpg").version_name("large"), "photo_large.jpg"
        )

    def test_original_name_from_jpeg_version_of_png(self):
        version = self.file_object("opaque.png").version_generate("large")
        self.assertEqual(version.original_filename, "opaque.png")
        jpeg_version = self.file_object("photo.jpg").version_generate("large")
        self.assertEqual(jpeg_version.original_filename, "photo.jpg")

    def test_link_images_points_to_png_original(self):
        html = (
            '<p><img src="/media/_versions/test/opaque_huge.png.jpg"></p>'
            '<p><img src="/media/_versions/test/photo_extra_large.jpg"></p>'
            '<p><img src="/media/_versions/test/odd.png_huge.jpg"></p>'
        )
        soup = utils.linkImages(bs(html, "html.parser"))
        links = [a["href"] for a in soup.find_all("a")]
        self.assertEqual(
            links,
            [
                "/media/uploads/test/opaque.png",
                "/media/uploads/test/photo.jpg",
                "/media/uploads/test/odd.png.jpg",
            ],
        )


class PastedImageTest(TestCase):
    """Images pasted into the editor are stored as files, never embedded
    (newsroom/pasted_images.py)."""

    VERSION_SRC = (
        r'src="/media/_versions/images/pasted/\d{4}/\d{2}/'
        r'pasted-[0-9a-f]{8}_extra_large\.jpg"'
    )

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Pasted", slug="pasted")

    def setUp(self):
        import shutil
        import tempfile

        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)

    @staticmethod
    def image_bytes(fmt="PNG", size=(400, 300), color=(200, 30, 30, 255), mode="RGBA"):
        import io

        from PIL import Image

        out = io.BytesIO()
        Image.new(mode, size, color).save(out, fmt)
        return out.getvalue()

    def data_uri(self, data, mime="image/png"):
        import base64

        return f"data:{mime};base64," + base64.b64encode(data).decode()

    def stored_originals(self):
        import glob

        return glob.glob(
            os.path.join(self.media_root, "uploads/images/pasted/*/*/pasted-*.jpg")
        )

    def open_only_original(self):
        from PIL import Image

        files = self.stored_originals()
        self.assertEqual(len(files), 1)
        return Image.open(files[0])

    def make_article(self, body):
        return Article.objects.create(
            title="Pasted images", category=self.category, body=body
        )

    def fake_response(self, status=200, content_type="image/png", body=b"", location=None):
        from unittest.mock import MagicMock

        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.is_redirect = location is not None
        response.status_code = status
        response.headers = {"Content-Type": content_type}
        if location:
            response.headers["Location"] = location
        response.iter_content.return_value = [body]
        return response

    def test_embedded_image_is_stored_as_jpeg(self):
        article = self.make_article(
            f'<p>Text</p><p><img src="{self.data_uri(self.image_bytes())}" '
            'width="400" height="300"></p>'
        )
        self.assertNotIn("data:image", article.body)
        self.assertRegex(article.body, self.VERSION_SRC)
        self.assertNotIn('width="400"', article.body)
        with self.open_only_original() as im:
            self.assertEqual(im.format, "JPEG")
        self.assertEqual(utils.pasted_image_messages(article), [])

    def test_transparency_becomes_white(self):
        transparent = self.image_bytes(color=(0, 0, 0, 0))
        self.make_article(f'<img src="{self.data_uri(transparent)}">')
        with self.open_only_original() as im:
            r, g, b = im.convert("RGB").getpixel((10, 10))
            self.assertTrue(min(r, g, b) > 245)

    def test_wide_image_is_capped(self):
        wide = self.image_bytes(fmt="JPEG", size=(3000, 1000), mode="RGB", color=(1, 2, 3))
        self.make_article(f'<img src="{self.data_uri(wide, "image/jpeg")}">')
        with self.open_only_original() as im:
            self.assertEqual(im.size, (2000, 667))

    def test_corrupt_embedded_image_is_removed_with_warning(self):
        article = self.make_article(
            '<p>Before</p><img src="data:image/png;base64,bm90IGFuIGltYWdl"><p>After</p>'
        )
        self.assertNotIn("<img", article.body)
        self.assertIn("After", article.body)
        messages_ = utils.pasted_image_messages(article)
        self.assertEqual(len(messages_), 1)
        self.assertIn("was removed", messages_[0])

    def test_google_image_is_downloaded(self):
        from unittest.mock import patch

        src = "https://lh7-rt.googleusercontent.com/docsz/abc123"
        response = self.fake_response(body=self.image_bytes())
        with patch("newsroom.pasted_images.requests.get", return_value=response) as get:
            article = self.make_article(f'<img src="{src}">')
        get.assert_called_once()
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertNotIn("googleusercontent", article.body)
        self.assertRegex(article.body, self.VERSION_SRC)

    def test_google_failure_keeps_link_and_warns_once(self):
        from unittest.mock import patch

        src = "https://lh3.googleusercontent.com/failing"
        response = self.fake_response(status=403)
        with patch("newsroom.pasted_images.requests.get", return_value=response) as get:
            article = self.make_article(f'<img src="{src}">')
            article.save()  # a second save in the same request: no retry
        self.assertEqual(get.call_count, 1)
        self.assertIn(src, article.body)
        messages_ = utils.pasted_image_messages(article)
        self.assertEqual(len(messages_), 1)
        self.assertIn("error 403", messages_[0])

    def test_google_redirect_elsewhere_is_refused(self):
        from unittest.mock import patch

        src = "https://lh3.googleusercontent.com/redirects"
        response = self.fake_response(location="http://169.254.169.254/latest")
        with patch("newsroom.pasted_images.requests.get", return_value=response) as get:
            article = self.make_article(f'<img src="{src}">')
        self.assertEqual(get.call_count, 1)
        self.assertIn(src, article.body)
        self.assertIn("another site", utils.pasted_image_messages(article)[0])

    def test_other_remote_images_are_left_alone(self):
        from unittest.mock import patch

        src = "https://images.example.org/picture.jpg"
        with patch("newsroom.pasted_images.requests.get") as get:
            article = self.make_article(f'<img src="{src}">')
        get.assert_not_called()
        self.assertIn(src, article.body)
        self.assertEqual(utils.pasted_image_messages(article), [])

    def test_local_file_images_warn(self):
        article = self.make_article('<img src="file:///C:/Users/x/image001.png">')
        self.assertIn("own computer", utils.pasted_image_messages(article)[0])

    def _user(self, username, is_staff):
        user = User.objects.create_user(username, f"{username}@example.com", "abcde")
        user.is_staff = is_staff
        user.save()
        return user

    def upload(self, data, name="pasted.png"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.client.post(
            reverse("newsroom:article.image_upload"),
            {"upload": SimpleUploadedFile(name, data, content_type="image/png")},
        )

    def test_staff_upload_returns_ckeditor_json(self):
        self.client.force_login(self._user("uploader", is_staff=True))
        response = self.upload(self.image_bytes())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["uploaded"], 1)
        self.assertRegex(f'src="{data["url"]}"', self.VERSION_SRC)
        self.assertTrue(data["url"].endswith(data["fileName"]))
        self.assertEqual(len(self.stored_originals()), 1)

    def test_non_staff_upload_is_forbidden(self):
        self.client.force_login(self._user("notstaffup", is_staff=False))
        response = self.upload(self.image_bytes())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["uploaded"], 0)
        self.assertEqual(self.stored_originals(), [])

    def test_upload_rejects_non_image(self):
        self.client.force_login(self._user("uploader2", is_staff=True))
        response = self.upload(b"this is not an image", name="notes.txt")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["uploaded"], 0)


HALF = {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.5}


class PhotoLibraryTest(TestCase):
    """The photo picker in the article editors."""

    def setUp(self):
        import shutil
        import tempfile

        from django.core.cache import cache

        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        private_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, private_root, ignore_errors=True)
        override = override_settings(
            MEDIA_ROOT=self.media_root,
            PRIVATE_MEDIA_ROOT=private_root,
            CACHES={
                "default": {
                    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                    "LOCATION": "photo-library-test",
                }
            },
        )
        override.enable()
        self.addCleanup(override.disable)
        cache.clear()
        self.staff = User.objects.create_user("picker", "p@example.com", "abcde")
        self.staff.is_staff = True
        self.staff.save()
        self.client.force_login(self.staff)
        self.ashraf = "uploads/images/photographers/Ashraf Hendricks"
        self.add(f"{self.ashraf}/betway-1.jpg", age=300)
        self.add(f"{self.ashraf}/betway-2.jpg", age=200)
        self.add("uploads/images/photographers/judas_sekwela/school.jpg", age=100)
        self.add("uploads/images/Graphics/map.png", age=400)

    def add(self, path, size=(1500, 1000), age=0, **options):
        import time

        from PIL import Image

        full = os.path.join(self.media_root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        Image.new("RGB", size, (10, 90, 160)).save(full, **options)
        os.utime(full, (time.time() - age, time.time() - age))
        return path

    def image_file(self, name="new photo.JPG", size=(1500, 1000), fmt="JPEG", **options):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", size, (10, 90, 160)).save(out, fmt, **options)
        return SimpleUploadedFile(name, out.getvalue())

    def get(self, view="list", /, **params):
        return self.client.get(reverse(f"newsroom:photos.{view}"), params)

    def post(self, view, /, **params):
        return self.client.post(reverse(f"newsroom:photos.{view}"), params)

    def names(self, response):
        return [p["name"] for p in response.json()["photos"]]

    def size_of(self, path):
        from PIL import Image

        with Image.open(os.path.join(self.media_root, path)) as im:
            return im.size

    def test_only_staff(self):
        for client in (Client(), Client()):
            for name in ("list", "details", "thumb", "uses"):
                response = client.get(reverse(f"newsroom:photos.{name}"))
                self.assertEqual(response.status_code, 403)
            for name in ("upload", "folder", "edit", "use"):
                response = client.post(reverse(f"newsroom:photos.{name}"))
                self.assertEqual(response.status_code, 403)
            reader = User.objects.create_user(f"reader{id(client)}", "", "abcde")
            client.force_login(reader)
            self.assertEqual(
                client.get(reverse("newsroom:photos.list")).status_code, 403
            )

    def test_latest_photos_from_every_folder(self):
        self.assertEqual(
            self.names(self.get()),
            ["school.jpg", "betway-2.jpg", "betway-1.jpg", "map.png"],
        )

    def test_folder_lists_folders_and_photos(self):
        data = self.get(folder="uploads/images/photographers").json()
        self.assertEqual(
            [f["name"] for f in data["folders"]], ["Ashraf Hendricks", "judas_sekwela"]
        )
        self.assertEqual(data["photos"], [])
        response = self.get(folder=self.ashraf)
        self.assertEqual(self.names(response), ["betway-2.jpg", "betway-1.jpg"])

    def test_search_matches_folder_and_file_names(self):
        response = self.get(q="ashraf betway-1")
        self.assertEqual(self.names(response), ["betway-1.jpg"])
        response = self.get(q="Judas Sekwela")
        self.assertEqual(self.names(response), ["school.jpg"])
        self.assertEqual(
            [f["name"] for f in response.json()["folders"]], ["judas_sekwela"]
        )

    def test_old_sized_copies_are_left_out(self):
        self.add(f"{self.ashraf}/betway-1_extra_large.jpg")
        self.add(f"{self.ashraf}/really_large.jpg")
        names = self.names(self.get(folder=self.ashraf))
        self.assertNotIn("betway-1_extra_large.jpg", names)
        self.assertIn("really_large.jpg", names)

    def test_pages(self):
        from unittest.mock import patch

        with patch("newsroom.photo_library.PER_PAGE", 3):
            first, second = self.get().json(), self.get(page=2).json()
        self.assertEqual((len(first["photos"]), first["more"]), (3, True))
        self.assertEqual((len(second["photos"]), second["more"]), (1, False))

    def test_paths_outside_the_library_are_refused(self):
        self.add("uploads/secret.jpg")
        for path in (
            "uploads/secret.jpg",
            "uploads/images/../secret.jpg",
            "../../etc/passwd",
            "uploads/images_other/x.jpg",
            "uploads/images/.hidden/x.jpg",
        ):
            self.assertEqual(self.get("details", path=path).status_code, 400)
            self.assertEqual(self.get("thumb", path=path).status_code, 400)
            self.assertEqual(self.post("use", path=path).status_code, 400)
            self.assertEqual(
                self.edit(path, crop=HALF).status_code,
                400,
            )
        for folder in ("uploads", "uploads/images/..", "/etc"):
            self.assertEqual(self.get(folder=folder).status_code, 400)
            response = self.post("upload", folder=folder, photo=self.image_file())
            self.assertEqual(response.status_code, 400)

    def test_credit_comes_from_the_folder(self):
        credits = {p["name"]: p["credit"] for p in self.get().json()["photos"]}
        self.assertEqual(credits["betway-1.jpg"], "Ashraf Hendricks")
        self.assertEqual(credits["school.jpg"], "Judas Sekwela")
        self.assertEqual(credits["map.png"], "")

    def test_thumbnail(self):
        response = self.get("thumb", path=f"{self.ashraf}/betway-1.jpg")
        self.assertEqual(response.status_code, 302)
        self.assertIn("betway-1_medium.jpg", response["Location"])

    def test_size_is_chosen_for_the_layout(self):
        path = f"{self.ashraf}/betway-1.jpg"
        other = "uploads/images/Graphics/map.png"
        response = self.client.post(
            reverse("newsroom:photos.use"), {"path": [path, other]}
        )
        srcs = response.json()["srcs"]
        self.assertEqual(
            srcs[0],
            "/media/_versions/images/photographers/Ashraf%20Hendricks/betway-1_extra_large.jpg",
        )
        self.assertIn("map_extra_large.png.jpg", srcs[1])
        src = self.post("use", path=path, wide="1").json()["srcs"][0]
        self.assertIn("betway-1_huge.jpg", src)
        self.assertEqual(self.get("details", src=srcs[0]).json()["path"], path)
        details = self.get("details", src="https://groundup.org.za" + src).json()
        self.assertEqual(details["path"], path)
        self.assertEqual((details["width"], details["height"]), (1500, 1000))
        details = self.get("details", src=srcs[1]).json()
        self.assertEqual(details["path"], other)

    def test_upload(self):
        self.get()  # fills the cache
        response = self.post("upload", folder=self.ashraf, photo=self.image_file())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["path"], f"{self.ashraf}/new_photo.jpg")
        self.assertEqual(data["credit"], "Ashraf Hendricks")
        self.assertEqual(self.names(self.get())[0], "new_photo.jpg")
        again = self.post("upload", folder=self.ashraf, photo=self.image_file()).json()
        self.assertNotEqual(again["path"], data["path"])

    def test_upload_keeps_the_file_as_it_is(self):
        upload = self.image_file()
        data = upload.read()
        upload.seek(0)
        path = self.post("upload", folder=self.ashraf, photo=upload).json()["path"]
        with open(os.path.join(self.media_root, path), "rb") as f:
            self.assertEqual(f.read(), data)

    def test_sideways_phone_photo_is_turned(self):
        from PIL import Image

        exif = Image.Exif()
        exif[0x0112] = 6
        upload = self.image_file(exif=exif)
        path = self.post("upload", folder=self.ashraf, photo=upload).json()["path"]
        self.assertEqual(self.size_of(path), (1000, 1500))

    def test_upload_refuses_what_is_not_a_photo(self):
        from unittest.mock import patch

        from django.core.files.uploadedfile import SimpleUploadedFile

        bad = SimpleUploadedFile("page.jpg", b"<script>alert(1)</script>")
        response = self.post("upload", folder=self.ashraf, photo=bad)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Please use a JPEG", response.json()["error"])
        bitmap = self.image_file("x.bmp", fmt="BMP")
        response = self.post("upload", folder=self.ashraf, photo=bitmap)
        self.assertEqual(response.status_code, 400)
        with patch("newsroom.photo_library.MAX_UPLOAD_SIZE", 100):
            response = self.post("upload", folder=self.ashraf, photo=self.image_file())
        self.assertIn("larger than", response.json()["error"])
        self.assertEqual(self.post("upload", folder=self.ashraf).status_code, 400)

    def test_upload_gets_the_right_extension(self):
        upload = self.image_file("page.html")
        path = self.post("upload", folder=self.ashraf, photo=upload).json()["path"]
        self.assertEqual(path, f"{self.ashraf}/page.jpg")

    def test_new_folder(self):
        parent = "uploads/images/photographers"
        response = self.post("folder", parent=parent, name="  Thembi Siaga/.. ")
        self.assertEqual(response.json()["path"], f"{parent}/Thembi Siaga")
        response = self.post("folder", parent=parent, name="Thembi Siaga")
        self.assertIn("already", response.json()["error"])
        self.assertEqual(self.post("folder", parent=parent, name="..").status_code, 400)

    def edit(self, path, **edits):
        import json

        return self.post("edit", path=path, edits=json.dumps(edits))

    def open(self, path):
        from PIL import Image

        with Image.open(os.path.join(self.media_root, path)) as im:
            im.load()
            return im

    def noisy(self, path, size=(1500, 1000), **options):
        from PIL import Image

        im = Image.effect_noise(size, 90).convert("RGB")
        full = os.path.join(self.media_root, path)
        im.save(full, quality=95, **options)
        return path

    def test_crop_makes_a_copy(self):
        path = f"{self.ashraf}/betway-1.jpg"
        data = self.edit(path, crop=HALF).json()
        self.assertEqual(data["path"], f"{self.ashraf}/betway-1_crop.jpg")
        self.assertEqual((data["width"], data["height"]), (750, 500))
        self.assertEqual(self.size_of(path), (1500, 1000))
        self.assertNotEqual(self.edit(path, crop=HALF).json()["path"], data["path"])
        again = self.edit(data["path"], turn=90).json()
        self.assertEqual(again["path"], f"{self.ashraf}/betway-1_edited.jpg")

    def test_bad_edits(self):
        path = f"{self.ashraf}/betway-1.jpg"
        for edits in (
            {},
            {"crop": {"x": 0, "y": 0, "w": 0.01, "h": 0.5}},
            {"crop": {"x": -1, "y": 0, "w": 0.5, "h": 0.5}},
            {"crop": {"x": float("nan"), "y": 0, "w": 0.5, "h": 0.5}},
            {"crop": {"x": "x", "y": 0, "w": 0.5, "h": 0.5}},
            {"crop": {"x": 0}},
            {"crop": 5},
            {"turn": 45},
            {"turn": [90]},
            {"angle": 80},
            {"areas": [{"kind": "wobble", **HALF}]},
            {"areas": [5]},
            {"areas": "x"},
            {"areas": [{"kind": "blur", **HALF}] * 100},
            {"light": {"brightness": 7}},
            {"light": {"shadows": -1}},
            {"light": [1]},
        ):
            with self.subTest(edits=edits):
                self.assertEqual(self.edit(path, **edits).status_code, 400)
        for text in ("", "[]", "nonsense"):
            response = self.post("edit", path=path, edits=text)
            self.assertEqual(response.status_code, 400)

    def test_turn_is_clockwise(self):
        from PIL import Image

        path = f"{self.ashraf}/turn.png"
        im = Image.new("RGB", (300, 200), "white")
        im.paste("red", (0, 0, 100, 100))  # top left
        im.save(os.path.join(self.media_root, path))
        turned = self.open(self.edit(path, turn=90).json()["path"])
        self.assertEqual(turned.size, (200, 300))
        self.assertEqual(turned.convert("RGB").getpixel((150, 50)), (255, 0, 0))

    def test_straighten_leaves_no_empty_corners(self):
        path = f"{self.ashraf}/betway-1.jpg"
        for angle in (-10, 4.5):
            im = self.open(self.edit(path, angle=angle).json()["path"])
            self.assertEqual(im.size, (1500, 1000))
            for corner in ((0, 0), (1499, 0), (0, 999), (1499, 999)):
                self.assertGreater(im.getpixel(corner)[2], 140)

    def test_covered_area_is_black(self):
        path = self.noisy(f"{self.ashraf}/id-book.jpg")
        area = {"kind": "cover", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.1}
        im = self.open(self.edit(path, areas=[area]).json()["path"])
        self.assertLess(max(hi for _, hi in im.crop((304, 204, 596, 296)).getextrema()), 12)
        self.assertGreater(im.crop((700, 500, 900, 600)).getextrema()[0][1], 200)

    def test_blur_throws_the_detail_away(self):
        from PIL import ImageStat

        path = self.noisy(f"{self.ashraf}/face.jpg")
        area = {"kind": "blur", "x": 0.2, "y": 0.2, "w": 0.4, "h": 0.4}
        im, again = [
            self.open(self.edit(path, areas=[area]).json()["path"]).convert("L")
            for _ in range(2)
        ]
        inside = ImageStat.Stat(im.crop((400, 300, 800, 500))).stddev[0]
        outside = ImageStat.Stat(im.crop((1000, 700, 1400, 900))).stddev[0]
        self.assertLess(inside, 20)
        self.assertGreater(outside, 50)
        spots = [(x, y) for x in (400, 600, 800) for y in (300, 400, 500)]
        apart = [abs(im.getpixel(spot) - again.getpixel(spot)) for spot in spots]
        self.assertGreater(max(apart), 3)

    def mark(self, *points, **values):
        return {"points": points, "size": 0.1, "color": "#ffeb3b", **values}

    def test_highlight(self):
        from PIL import Image

        path = f"{self.ashraf}/page.png"
        im = Image.new("RGB", (400, 200), "white")
        im.paste("black", (0, 0, 100, 200))
        im.save(os.path.join(self.media_root, path))
        across = self.mark([0.1, 0.5], [0.9, 0.5])
        data = self.edit(path, marks=[across]).json()
        new = self.open(data["path"])
        self.assertEqual(new.getpixel((250, 100)), (255, 235, 59))
        self.assertEqual(new.getpixel((250, 117)), (255, 235, 59))
        self.assertEqual(new.getpixel((250, 125)), (255, 255, 255))
        self.assertEqual(new.getpixel((60, 100)), (0, 0, 0))
        # nothing is hidden, so this is an ordinary copy
        self.assertEqual(data["path"], f"{self.ashraf}/page_edited.png")
        self.assertFalse(RedactedPhoto.objects.exists())

    def test_highlight_on_a_transparent_image(self):
        from PIL import Image

        path = f"{self.ashraf}/logo.png"
        Image.new("RGBA", (400, 200)).save(os.path.join(self.media_root, path))
        marks = [self.mark([0.1, 0.5], [0.9, 0.5])]
        new = self.open(self.edit(path, marks=marks).json()["path"])
        self.assertEqual(new.getpixel((200, 100)), (255, 235, 59, 255))
        self.assertEqual(new.getpixel((200, 20))[3], 0)

    def test_highlight_does_not_uncover_anything(self):
        path = self.noisy(f"{self.ashraf}/face.jpg")
        areas = [{"kind": "cover", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.2}]
        marks = [self.mark([0.1, 0.3], [0.5, 0.3])]
        data = self.edit(path, areas=areas, marks=marks).json()
        im = self.open(data["path"])
        self.assertLess(max(im.getpixel((im.width * 3 // 10, im.height * 3 // 10))), 5)
        self.assertEqual(RedactedPhoto.objects.get().redacted, data["path"])

    def test_bad_highlights(self):
        path = self.noisy(f"{self.ashraf}/face.jpg")
        good = self.mark([0.1, 0.5], [0.9, 0.5])
        for bad in (
            {"color": "red"},
            {"color": None},
            {"size": 0},
            {"size": 5},
            {"points": []},
            {"points": [[0.1, 0.5]]},
            {"points": [[0.1, 0.5], [0.1]]},
            {"points": [[0.1, 0.5], [0.1, 9]]},
            {"points": [[0.1, 0.5], [0.1, "0.5"]]},
            {"points": [[0.1, 0.5]] * 10001},
        ):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(self.edit(path, marks=[{**good, **bad}]).status_code, 400)
        for marks in ("x", ["x"], [good] * 101):
            self.assertEqual(self.edit(path, marks=marks).status_code, 400)

    def test_blurred_text_keeps_only_a_few_colours(self):
        from PIL import Image, ImageDraw

        from newsroom import photo_edits

        im = Image.new("RGB", (1000, 400), "white")
        for x in range(100, 900, 40):
            ImageDraw.Draw(im).rectangle((x, 150, x + 15, 250), fill="black")
        area = {"kind": "blur", "x": 0.1, "y": 0.375, "w": 0.8, "h": 0.25}
        with mock.patch.object(photo_edits, "BLUR_NOISE", 0):
            blurred = photo_edits.apply(im, photo_edits.clean({"areas": [area]}))
        line = [blurred.getpixel((x, 200))[0] for x in range(150, 850)]
        self.assertLess(max(line) - min(line), 25)

    def test_hidden_things_do_not_lead_to_the_original(self):
        from PIL import Image

        exif = Image.Exif()
        exif[0x010E] = "Thandi M, aged 14, outside court"
        path = self.noisy(
            f"{self.ashraf}/thandi.jpg", exif=exif.tobytes(), comment=b"Thandi comment"
        )
        area = {"kind": "blur", "x": 0.2, "y": 0.2, "w": 0.4, "h": 0.4}
        data = self.edit(path, areas=[area]).json()
        self.assertRegex(data["name"], r"^photo-[0-9a-f]{12}\.jpg$")
        self.assertEqual(data["credit"], "Ashraf Hendricks")
        with open(os.path.join(self.media_root, data["path"]), "rb") as f:
            self.assertNotIn(b"Thandi", f.read())
        data = self.edit(path, turn=180).json()
        self.assertIn("Thandi", data["suggested_caption"])

    def redact(self, path, **params):
        import json

        area = {"kind": "cover", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.1}
        edits = json.dumps({"areas": [area]})
        return self.post("edit", path=path, edits=edits, **params).json()

    def public(self, path):
        return os.path.exists(os.path.join(self.media_root, path))

    def article(self, path, title="Court case", **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            article = Article.objects.create(
                title=title,
                category=Category.objects.get_or_create(name="News", slug="news")[0],
                body=f'<p>Text.</p><p><img src="{self.src(path)}"></p>' if path else "",
                **kwargs,
            )
        return article

    def src(self, path):
        return self.post("use", path=path).json()["srcs"][0]

    def test_original_is_private_after_saving(self):
        path = self.noisy(f"{self.ashraf}/Thandi (14) & co.jpg")
        article = self.article(path)
        sizes = "_versions/images/photographers/Ashraf Hendricks/Thandi (14) & co"
        self.get("thumb", path=path)
        self.assertTrue(self.public(f"{sizes}_extra_large.jpg"))
        old_size = self.add(f"{self.ashraf}/Thandi (14) & co_large.jpg")
        crop = self.edit(path, crop=HALF).json()["path"]
        neighbour = self.add(f"{self.ashraf}/Thandi (14) & co 2.jpg")

        uses = self.get("uses", path=path, page=article.get_absolute_url(), src=self.src(path))
        self.assertEqual(uses.json()["uses"], [])
        data = self.redact(path)
        self.assertTrue(self.public(path))
        with self.captureOnCommitCallbacks(execute=True):
            article.body = article.body.replace(self.src(path), self.src(data["path"]))
            article.save()
        for name in (path, old_size, crop):
            self.assertFalse(self.public(name), name)
        self.assertEqual(
            [n for n in os.listdir(os.path.join(self.media_root, os.path.dirname(sizes)))
             if "Thandi" in n],
            [],
        )
        self.assertTrue(self.public(neighbour))
        self.assertTrue(self.public(data["path"]))
        self.assertNotIn("Thandi (14) & co.jpg", self.names(self.get(q="Thandi")))

        record = RedactedPhoto.objects.get()
        self.assertIsNotNone(record.made_private)
        self.assertEqual(record.user, self.staff)
        url = reverse("newsroom:photos.original", args=[record.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        response.close()
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_original_stays_while_it_is_used(self):
        from filebrowser.base import FileObject

        path = self.noisy(f"{self.ashraf}/march.jpg")
        other = self.article(path, title="Another story")
        article = self.article(path, summary_image=FileObject(path))
        uses = self.get("uses", path=path, page=article.get_absolute_url(), src=self.src(path))
        data = self.redact(path)
        self.assertEqual(
            sorted(uses.json()["uses"]),
            ["the article “Another story”", "the summary image of article “Court case”"],
        )
        new = self.src(data["path"])
        with self.captureOnCommitCallbacks(execute=True):
            article.body = article.body.replace(self.src(path), new)
            article.save()
        self.assertTrue(self.public(path))
        self.assertIsNone(RedactedPhoto.objects.get().made_private)
        with self.captureOnCommitCallbacks(execute=True):
            other.body = "<p>No photo.</p>"
            other.save()
            article.summary_image = FileObject(data["path"])
            article.save()
        self.assertFalse(self.public(path))

    def test_original_can_stay_public(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        self.article(self.redact(path, hide_original="0")["path"])
        self.assertTrue(self.public(path))
        self.staff.is_superuser = True
        self.staff.save()
        url = reverse("admin:newsroom_redactedphoto_changelist")
        self.assertContains(self.client.get(url), "chosen by the editor")
        pk = RedactedPhoto.objects.get().pk
        self.client.post(url, {"action": "make_private", "_selected_action": [pk]})
        self.assertFalse(self.public(path))

    def save(self, article, **values):
        with self.captureOnCommitCallbacks(execute=True):
            for name, value in values.items():
                setattr(article, name, value)
            article.save()

    def test_other_uses_on_the_same_page(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        src = self.src(path)
        article = self.article(path)
        page = article.get_absolute_url()
        uses = self.get("uses", path=path, page=page).json()["uses"]
        self.assertEqual(uses, ["this article"])
        self.save(article, body=f'<p><img src="{src}"></p><p><img src="{src}"></p>')
        uses = self.get("uses", path=path, page=page, src=src).json()["uses"]
        self.assertEqual(uses, ["another place in this article"])
        self.save(article, body=article.body.replace(src, self.src(self.redact(path)["path"]), 1))
        self.assertTrue(self.public(path))

    def test_original_is_private_when_the_last_page_drops_it(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        other = self.article(path, title="Other")
        self.article(self.redact(path)["path"])
        self.assertTrue(self.public(path))
        with self.captureOnCommitCallbacks(execute=True):
            other.delete()
        self.assertFalse(self.public(path))

    def test_redacting_twice_hides_the_first_original_too(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        first = self.redact(path, hide_original="0")["path"]
        article = self.article(first)
        other = self.article(path, title="Other")
        self.assertTrue(self.public(path))
        src = self.src(first)
        uses = self.get("uses", path=first, page=article.get_absolute_url(), src=src)
        self.assertEqual(uses.json()["uses"], ["the article “Other”"])
        self.save(article, body=article.body.replace(src, self.src(self.redact(first)["path"])))
        self.assertFalse(self.public(first))
        self.save(other, body="")
        self.assertFalse(self.public(path))

    def test_link_to_the_original(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        self.assertEqual(self.get("details", path=path).json()["original_url"], "")
        first = self.redact(path)["path"]
        self.article(first)
        self.assertFalse(self.public(path))
        second = self.redact(first)["path"]
        crop = self.edit(second, crop=HALF).json()["path"]
        for redacted in (first, second, crop):
            url = self.get("details", path=redacted).json()["original_url"]
            record = RedactedPhoto.objects.get(redacted=first)
            self.assertEqual(url, reverse("newsroom:photos.original", args=[record.pk]))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(Client().get(url).status_code, 403)
        photos = {p["path"]: p for p in self.get(folder=self.ashraf).json()["photos"]}
        self.assertEqual(photos[second]["original_url"], url)

    def test_crop_that_is_used_elsewhere(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        crop = self.edit(path, crop=HALF).json()["path"]
        self.article(crop, title="Other")
        self.article(self.redact(path)["path"])
        self.assertFalse(self.public(path))
        self.assertTrue(self.public(crop))
        self.staff.is_superuser = True
        self.staff.save()
        url = reverse("admin:newsroom_redactedphoto_changelist")
        self.assertContains(self.client.get(url), "a copy is used in")
        post = {"action": "make_public", "_selected_action": [RedactedPhoto.objects.get().pk]}
        self.assertContains(self.client.post(url, post, follow=True), "is now public")
        self.assertTrue(self.public(path))

    def test_names_of_private_photos_are_not_used_again(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        crop = self.edit(path, crop=HALF).json()["path"]
        self.article(self.redact(path)["path"])
        self.assertFalse(self.public(crop))
        new = self.post("upload", folder=self.ashraf, photo=self.image_file("march.jpg"))
        self.assertNotEqual(new.json()["path"], path)

    def test_photo_that_is_only_named_like_a_copy(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        other = self.noisy(f"{self.ashraf}/march_crop_farmers.jpg")
        self.article(self.redact(path)["path"])
        self.assertTrue(self.public(other))

    def test_photo_with_a_percent_sign_in_its_name(self):
        from filebrowser.base import FileObject

        from newsroom import private_originals

        path = self.noisy(f"{self.ashraf}/a%20b.jpg")
        self.article(None, primary_image=FileObject(path))
        self.assertEqual(len(private_originals.still_used(path)), 1)

    def tell(self, article):
        from newsroom import private_originals

        said = []
        fake = mock.Mock(**{
            f"{level}.side_effect": lambda request, text: said.append(text)
            for level in ("info", "warning", "error")
        })
        with mock.patch.object(private_originals, "messages", fake):
            with self.captureOnCommitCallbacks(execute=True):
                article.save()
                private_originals.tell_editor(None, article)
        return said

    def test_editor_is_told_what_happened_to_the_original(self):
        from newsroom import private_originals

        path = self.noisy(f"{self.ashraf}/march.jpg")
        old = self.src(path)
        other = self.article(path, title="Other")
        article = self.article(self.redact(path)["path"])
        said = self.tell(article)
        self.assertEqual(len(said), 1)
        self.assertIn("is still public because it is used in", said[0])
        self.assertIn("“Other”", said[0])
        with mock.patch.object(private_originals.shutil, "move", side_effect=OSError):
            self.save(other, body="")
            self.assertIn("could not be moved", self.tell(article)[0])
        self.assertIn("is now staff only", self.tell(article)[0])
        # another editor had the old photo open
        other = Article.objects.get(pk=other.pk)
        other.body = f'<p><img src="{old}"></p>'
        self.assertIn("won't show here", self.tell(other)[0])

    def test_revert_does_not_bring_the_original_back(self):
        self.staff.is_superuser = True
        self.staff.save()
        for hide in "10":
            path = self.noisy(f"{self.ashraf}/march{hide}.jpg")
            article = self.article(path, title=f"Revert {hide}")
            new = self.src(self.redact(path, hide_original=hide)["path"])
            self.save(article, body=f'<p><img src="{new}"></p>')
            entry = article.history.order_by("-pk").first()
            url = reverse("admin:newsroom_articlehistory_revert", args=[entry.pk, "body"])
            self.assertContains(self.client.post(url, follow=True), "was not changed")
            article.refresh_from_db()
            self.assertNotIn(f"march{hide}", article.body)

    def test_phone_photo_with_a_second_picture_inside(self):
        import io

        from PIL import Image

        im = Image.effect_noise((1500, 1000), 30).convert("RGB")
        exif = Image.Exif()
        exif[0x010E] = "A march in Khayelitsha on Tuesday"
        exif.get_ifd(0x8825)[1] = "S"
        out = io.BytesIO()
        im.save(out, "MPO", save_all=True, append_images=[im.resize((750, 500))], exif=exif)
        photo = self.image_file("IMG_1.jpg")
        photo.file, photo.size = out, len(out.getvalue())
        out.seek(0)
        data = self.post("upload", folder=self.ashraf, photo=photo).json()
        self.assertTrue(data["can_edit"])
        self.assertEqual(data["suggested_caption"], "A march in Khayelitsha on Tuesday")
        with Image.open(os.path.join(self.media_root, data["path"])) as saved:
            self.assertEqual(saved.n_frames, 2)
            saved.seek(1)
            saved.load()
            saved.seek(0)
            self.assertNotIn(0x8825, saved.getexif())
        self.assertEqual(self.edit(data["path"], turn=90).status_code, 200)

    def test_two_redactions_of_one_photo(self):
        from newsroom import private_originals

        path = self.noisy(f"{self.ashraf}/march.jpg")
        crop = self.edit(path, crop=HALF).json()["path"]
        other = self.article(crop, title="Another story")
        data = self.redact(path)
        uses = self.get("uses", path=path).json()["uses"]
        self.assertEqual(uses, ["the article “Another story”"])
        self.article(data["path"])
        self.assertFalse(self.public(path))
        self.assertTrue(self.public(crop))
        self.assertFalse(RedactedPhoto.objects.exclude(made_private=None).exists())
        with self.captureOnCommitCallbacks(execute=True):
            new = self.src(self.redact(crop)["path"])
            other.body = other.body.replace(self.src(crop), new)
            other.save()
        self.assertFalse(self.public(crop))
        first, second = RedactedPhoto.objects.order_by("pk")
        for record in (first, second):
            self.assertIsNotNone(record.made_private)
            self.assertIsNotNone(private_originals.original_file(record))
        private_originals.make_public(first)
        self.assertTrue(self.public(path))
        self.assertTrue(self.public(crop))
        self.assertFalse(RedactedPhoto.objects.exclude(made_private=None).exists())

    def test_finds_every_kind_of_use(self):
        from django.contrib.flatpages.models import FlatPage

        from newsroom import private_originals

        path = f"{self.ashraf}/betway-1.jpg"
        self.assertEqual(private_originals.still_used(path), [])
        for address in (
            "/media/uploads/images/photographers/Ashraf%20Hendricks/betway-1.jpg",
            "/media/uploads/images/photographers/Ashraf Hendricks/betway-1_large.jpg",
            "https://groundup.org.za/media/_versions/images/photographers/"
            "Ashraf%20Hendricks/betway-1_extra_large.jpg?x=1",
        ):
            page = FlatPage.objects.create(url="/x/", title="X", content=f'<img src="{address}">')
            self.assertEqual(len(private_originals.still_used(path)), 1, address)
            page.delete()
        for address in (
            "/media/uploads/images/photographers/Ashraf%20Hendricks/betway-10.jpg",
            "/media/uploads/images/photographers/Ashraf%20Hendricks/betway-1.jpgx",
            "/media/uploads/images/betway-1.jpg",
        ):
            page = FlatPage.objects.create(url="/x/", title="X", content=f'<img src="{address}">')
            self.assertEqual(private_originals.still_used(path), [], address)
            page.delete()

    def test_saving_works_when_the_original_cannot_be_moved(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        data = self.redact(path)
        with override_settings(PRIVATE_MEDIA_ROOT=os.path.join(self.media_root, "oops")):
            with self.assertLogs("newsroom.private_originals", "ERROR"):
                self.article(data["path"])
        self.assertTrue(self.public(path))
        self.assertEqual(Article.objects.count(), 1)

    def test_saving_works_when_anything_goes_wrong(self):
        from newsroom import private_originals

        for name in ("_changed", "_tell"):
            with mock.patch.object(private_originals, name, side_effect=RuntimeError):
                with self.assertLogs("django.test", "ERROR"):
                    with self.captureOnCommitCallbacks(execute=True):
                        article = Article.objects.create(
                            title="Fine",
                            body="<p>Text.</p>",
                            category=Category.objects.get_or_create(name="News", slug="news")[0],
                        )
                        private_originals.tell_editor(None, article)
        self.assertEqual(Article.objects.count(), 2)

    def test_a_failed_move_is_undone(self):
        from unittest import mock

        from newsroom import private_originals

        path = self.noisy(f"{self.ashraf}/march.jpg")
        self.src(path)
        self.redact(path)
        real, calls = private_originals.shutil.move, []

        def move(old, new):
            calls.append(old)
            if len(calls) == 2:
                raise OSError("full")
            return real(old, new)

        with mock.patch.object(private_originals.shutil, "move", move):
            done = private_originals.make_private(RedactedPhoto.objects.all())
        self.assertEqual(done, [])
        self.assertTrue(self.public(path))

    def test_originals_in_the_admin(self):
        path = self.noisy(f"{self.ashraf}/march.jpg")
        self.redact(path)  # never saved in an article, so not listed
        self.article(self.redact(path)["path"])
        self.assertFalse(self.public(path))
        url = reverse("admin:newsroom_redactedphoto_changelist")
        response = self.client.get(url)
        self.assertContains(response, "march.jpg")
        self.assertEqual(response.context["cl"].result_count, 1)
        pk = RedactedPhoto.objects.get(saved=True).pk
        post = {"action": "make_public", "_selected_action": [pk]}
        self.client.post(url, post)
        self.assertFalse(self.public(path))  # no permission
        self.staff.is_superuser = True
        self.staff.save()
        self.add(path)
        self.assertContains(self.client.post(url, post, follow=True), "another photo")
        self.assertEqual(self.size_of(path), (1500, 1000))
        os.remove(os.path.join(self.media_root, path))
        self.client.post(url, post)
        self.assertTrue(self.public(path))
        with self.captureOnCommitCallbacks(execute=True):
            Article.objects.get().save()
        self.assertTrue(self.public(path))
        self.client.post(url, {**post, "action": "make_private"})
        self.assertFalse(self.public(path))

    def test_light(self):
        path = f"{self.ashraf}/betway-1.jpg"  # (10, 90, 160)
        before = self.open(path).getpixel((700, 500))

        def after(**light):
            im = self.open(self.edit(path, light=light).json()["path"])
            return im.getpixel((700, 500))

        self.assertGreater(after(brightness=0.5)[1], before[1] + 20)
        self.assertLess(after(brightness=-0.5)[1], before[1] - 20)
        self.assertGreater(after(shadows=1)[1], before[1] + 20)
        self.assertLess(after(warmth=1)[2], before[2] - 10)
        contrast = after(contrast=1)
        self.assertLess(contrast[1], before[1])
        self.assertGreater(contrast[2], before[2])

    def test_every_kind_of_image_can_be_edited(self):
        from PIL import Image

        everything = {
            "turn": 90,
            "angle": 3,
            "areas": [{"kind": "cover", **HALF}, {"kind": "blur", **HALF}],
            "crop": {"x": 0.1, "y": 0.1, "w": 0.8, "h": 0.8},
            "light": {"brightness": 0.2, "sharpness": 1, "shadows": 0.5},
        }
        for name, mode in (
            ("a.jpg", "L"),
            ("b.jpg", "CMYK"),
            ("c.png", "RGBA"),
            ("d.png", "P"),
            ("e.png", "LA"),
            ("f.gif", "P"),
            ("g.webp", "RGBA"),
            ("h.png", "1"),
        ):
            with self.subTest(name=name, mode=mode):
                path = f"{self.ashraf}/{name}"
                Image.new(mode, (400, 300)).save(os.path.join(self.media_root, path))
                response = self.edit(path, **everything)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["width"], 240)

    def test_caption_in_the_file_is_suggested(self):
        from PIL import Image

        for text, expected in (
            ("Residents of Kya Sands queue.", "Residents of Kya Sands queue."),
            ("OLYMPUS DIGITAL CAMERA", ""),
        ):
            exif = Image.Exif()
            exif[0x010E] = text
            path = self.add(f"{self.ashraf}/captioned.jpg", exif=exif)
            data = self.get("details", path=path).json()
            self.assertEqual(data["suggested_caption"], expected)

    def test_photo_that_cannot_be_read(self):
        path = f"{self.ashraf}/broken.jpg"
        with open(os.path.join(self.media_root, path), "wb") as f:
            f.write(b"nope")
        self.assertEqual(self.get("details", path=path).status_code, 400)
        self.assertEqual(self.post("use", path=path).status_code, 400)
        self.assertEqual(self.get("thumb", path=path).status_code, 302)

    def test_upload_named_like_a_version_is_still_listed(self):
        self.add(f"{self.ashraf}/march.jpg")
        response = self.post(
            "upload", folder=self.ashraf, photo=self.image_file("march_extra_large.jpg")
        )
        self.assertEqual(response.json()["name"], "march-extra_large.jpg")
        self.assertIn("march-extra_large.jpg", self.names(self.get(folder=self.ashraf)))

    def test_turned_photo_keeps_its_caption_but_not_its_place(self):
        from PIL import Image

        exif = Image.Exif()
        exif[0x0112] = 6
        exif[0x010E] = "Learners march to Parliament"
        exif.get_ifd(0x8825)[1] = "S"
        response = self.post(
            "upload", folder=self.ashraf, photo=self.image_file(exif=exif.tobytes())
        )
        photo = response.json()
        self.assertEqual(photo["suggested_caption"], "Learners march to Parliament")
        with Image.open(os.path.join(self.media_root, photo["path"])) as im:
            self.assertEqual(im.size, (1000, 1500))
            self.assertFalse(im.getexif().get_ifd(0x8825))

    def test_people_have_folders_first_and_then_authors(self):
        Author.objects.create(first_names="Joel", last_name="Cedras")
        Author.objects.create(first_names="ashraf", last_name="Hendricks")
        people = self.get("people").json()["people"]
        self.assertEqual(
            [(p["name"], p["photos"]) for p in people],
            [("Judas Sekwela", 1), ("Ashraf Hendricks", 2), ("Joel Cedras", 0)],
        )
        self.assertEqual(people[1]["path"], self.ashraf)
        self.assertEqual(people[2]["path"], "")

    def test_new_photographer_with_an_apostrophe(self):
        response = self.post(
            "folder", parent="uploads/images/photographers", name="J.P. O'Brien"
        )
        self.assertEqual(
            response.json()["path"], "uploads/images/photographers/J.P. O'Brien"
        )

    def test_enlarge_link_when_the_name_contains_a_size(self):
        from bs4 import BeautifulSoup

        from newsroom.utils import linkImages

        soup = BeautifulSoup(
            '<p><img src="/media/_versions/images/x_huge_crowd_huge.jpg"></p>',
            "html.parser",
        )
        self.assertEqual(
            linkImages(soup).find("a")["href"], "/media/uploads/images/x_huge_crowd.jpg"
        )


class EnlargedImageTest(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        from PIL import Image

        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)
        folder = os.path.join(self.media_root, "uploads", "test folder")
        os.makedirs(folder)
        Image.new("RGB", (4000, 3000), (1, 2, 3)).save(
            os.path.join(folder, "big photo.jpg")
        )
        Image.new("RGB", (900, 600), (1, 2, 3)).save(
            os.path.join(folder, "small.jpg")
        )

    def get(self, src):
        return Client().get("/image/enlarged/", {"src": src})

    def test_redirects_to_screen_sized_version(self):
        from PIL import Image

        response = self.get("/media/uploads/test%20folder/big%20photo.jpg")
        self.assertEqual(response.status_code, 302)
        self.assertIn("_versions/", response["Location"])
        self.assertIn("big%20photo_enlarged.jpg", response["Location"])
        self.assertIn("max-age", response["Cache-Control"])
        version = os.path.join(
            self.media_root, "_versions", "test folder", "big photo_enlarged.jpg"
        )
        with Image.open(version) as im:
            self.assertEqual(im.size, (1600, 1200))

    def test_never_upscales(self):
        from PIL import Image

        self.get("/media/uploads/test%20folder/small.jpg")
        version = os.path.join(
            self.media_root, "_versions", "test folder", "small_enlarged.jpg"
        )
        with Image.open(version) as im:
            self.assertEqual(im.size, (900, 600))

    def test_accepts_absolute_urls(self):
        response = self.get(
            "https://groundup.org.za/media/uploads/test%20folder/small.jpg"
        )
        self.assertEqual(response.status_code, 302)

    def test_rejects_paths_outside_uploads(self):
        for src in [
            "/media/uploads/../secret.jpg",
            "/media/_versions/test/small_huge.jpg",
            "/etc/passwd",
            "/media/uploads/test%20folder/notes.txt",
            "/media/uploads/test%20folder/missing.jpg",
            "",
        ]:
            with self.subTest(src=src):
                self.assertEqual(self.get(src).status_code, 404)
