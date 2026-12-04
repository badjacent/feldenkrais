"""Choosing the public link behind a lesson's "Open on phone" QR code."""

import asyncio
import json
import sys
from unittest.mock import MagicMock, patch

import pytest

import kb.web  # noqa: F401 - loads the app before its route modules
import phone_link
from phone_link import is_shareable_url, select_phone_link

STARIKA_MP3 = "https://sharonstarika.com/wp-content/uploads/2011/10/End-of-the-Twist-467.mp3"


@pytest.fixture(autouse=True)
def _default_allowlist(monkeypatch):
    monkeypatch.delenv("KB_PHONE_LINK_SOURCES", raising=False)
    monkeypatch.setenv("KB_BUCKET", "kb-bucket")


# ── Public link present ──

def test_direct_audio_wins_over_page():
    doc = {"source_url": "https://www.ryannagy.com/2022/feldenkrais-for-the-eyes/",
           "metadata": {"scraper": {"audio_url": "https://ryannagy.com/AY451HeadPelvisTongue.mp3"}}}
    assert select_phone_link(doc, "RYAN_NAGY") == {
        "url": "https://ryannagy.com/AY451HeadPelvisTongue.mp3", "kind": "audio"}


def test_starika_audio_url():
    doc = {"source_url": STARIKA_MP3, "metadata": {"scraper": {"audio_url": STARIKA_MP3}}}
    assert select_phone_link(doc, "SHARON_STARIKA") == {"url": STARIKA_MP3, "kind": "audio"}


def test_page_used_when_audio_is_not_shareable():
    doc = {"source_url": "https://feldenkraisuk.podbean.com/e/a-fresh-look-at-standing/",
           "metadata": {"scraper": {"audio_url": "https://cdn.example.com/a.mp3?token=abc"}}}
    assert select_phone_link(doc, "FELDENKRAIS_UK") == {
        "url": "https://feldenkraisuk.podbean.com/e/a-fresh-look-at-standing/", "kind": "page"}


def test_spaces_in_file_names_are_escaped():
    url = "https://openatm.org/atm/olena/Nitefor-AY263 Bending right and left-First.mp3"
    link = select_phone_link({"source_url": url, "metadata": {"scraper": {"audio_url": url}}}, "OPENATM")
    assert link["url"] == ("https://openatm.org/atm/olena/"
                           "Nitefor-AY263%20Bending%20right%20and%20left-First.mp3")


def test_public_youtube_channel_lesson():
    doc = {"source_url": "https://www.youtube.com/watch?v=4qM-aDQVf2I",
           "metadata": {"youtube": {"video_id": "4qM-aDQVf2I", "channel_name": "Feldenkrais Access"}}}
    assert select_phone_link(doc, "FELDENKRAIS_ACCESS_YOUTUBE") == {
        "url": "https://www.youtube.com/watch?v=4qM-aDQVf2I", "kind": "video"}


def test_youtube_source_never_offers_a_non_youtube_link():
    doc = {"source_url": "https://example.com/lesson", "metadata": {}}
    assert select_phone_link(doc, "SOME_CHANNEL_YOUTUBE") is None


def test_allowlist_can_be_set_per_deployment(monkeypatch):
    monkeypatch.setenv("KB_PHONE_LINK_SOURCES", "MY_FREE_SITE")
    doc = {"source_url": "https://free.example.org/lesson.mp3", "metadata": {}}
    assert select_phone_link(doc, "MY_FREE_SITE")["kind"] == "audio"
    assert select_phone_link({"source_url": STARIKA_MP3}, "SHARON_STARIKA") is None


# ── No public link ──

def test_no_link_when_lesson_has_no_urls():
    assert select_phone_link({"source_url": None, "metadata": {"scraper": {}}}, "SHARON_STARIKA") is None
    assert select_phone_link({}, "SHARON_STARIKA") is None
    assert select_phone_link({"source_url": None, "s3_key": "lessons/local.mp3"}, "LOCAL") is None
    assert select_phone_link({"source_url": "newmateria://submission/x"}, "Seg 2 TML") is None
    assert select_phone_link({"source_url": "alexander-yanai:ay140"}, "ALEXANDER_YANAI") is None


# ── Every source by default; narrowed per deployment ──

def test_every_source_qualifies_by_default():
    fp = {"source_url": "https://feldenkraisproject.com/lesson/activating-the-arches/",
          "metadata": {"scraper": {"audio_url": "https://feldenkraisproject.s3.us-east-2.amazonaws.com/a.mp3"}}}
    assert select_phone_link(fp, "FELDENKRAIS_PROJECT") == {
        "url": "https://feldenkraisproject.s3.us-east-2.amazonaws.com/a.mp3", "kind": "audio"}
    fm = {"source_url": "https://feldenkraismanhattantraining.com/courses/x/",
          "metadata": {"youtube": {"video_id": "OmYZYLAE_EQ"}}}
    assert select_phone_link(fm, "FELDENKRAIS_MANHATTAN")["url"] == "https://www.youtube.com/watch?v=OmYZYLAE_EQ"
    assert select_phone_link({"source_url": STARIKA_MP3}, None)["kind"] == "audio"


def test_narrowed_allowlist_refuses_other_sources(monkeypatch):
    monkeypatch.setenv("KB_PHONE_LINK_SOURCES", "SHARON_STARIKA, OPENATM")
    assert select_phone_link({"source_url": STARIKA_MP3}, "SHARON_STARIKA")["kind"] == "audio"
    assert select_phone_link({"source_url": "https://feldenkraisproject.com/lesson/a/"}, "FELDENKRAIS_PROJECT") is None
    assert select_phone_link({"source_url": STARIKA_MP3}, None) is None


# ── URLs that are never shared, whatever the source ──

@pytest.mark.parametrize("url", [
    "https://kb-bucket.s3.amazonaws.com/lessons/a.mp3?X-Amz-Signature=abc&X-Amz-Expires=7200",
    "https://media.example.com/a.mp3?Signature=abc&Expires=1",
    "http://locals-mac-mini.tailed6642.ts.net:8000/lesson/1",
    "http://100.86.234.81:8000/lesson/1",
    "http://localhost:8000/lesson/1",
    "https://user:pw@example.com/a.mp3",
    "https://kb-bucket.s3.amazonaws.com/lessons/a.mp3",
    "https://s3.us-east-1.amazonaws.com/kb-bucket/lessons/a.mp3",
    "s3://bucket/key.mp3",
    "newmateria://submission/x",
    "alexander-yanai:ay140",
    "",
    None,
])
def test_unshareable_urls(url):
    assert not is_shareable_url(url)
    doc = {"source_url": url, "metadata": {"scraper": {"audio_url": url}}}
    assert select_phone_link(doc, "FELDENKRAIS_PROJECT") is None


# ── QR code and route ──

def test_qr_code_is_drawn_locally():
    pytest.importorskip("segno")
    svg = phone_link.qr_svg(STARIKA_MP3)
    assert svg.startswith("<svg") and STARIKA_MP3 not in svg


def _route(db):
    from routes.lesson_data import api_lesson_phone_link
    web = sys.modules["web"]
    with patch.object(web, "_db", db), patch.object(web, "_set_source_access"):
        response = asyncio.run(api_lesson_phone_link(MagicMock(), "doc-1"))
    return response.status_code, json.loads(response.body)


def _db(source_name, accessible=True):
    db = MagicMock()
    db.is_document_accessible.return_value = accessible
    db.get_document.return_value = {"source_id": 17, "source_url": STARIKA_MP3,
                                    "metadata": {"scraper": {"audio_url": STARIKA_MP3}}}
    cursor = db.get_cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"name": source_name}
    return db


def test_route_returns_link_and_code():
    status, body = _route(_db("SHARON_STARIKA"))
    assert status == 200 and body["url"] == STARIKA_MP3 and body["kind"] == "audio"


def test_route_hides_lessons_the_viewer_cannot_open():
    status, body = _route(_db("SHARON_STARIKA", accessible=False))
    assert status == 404 and "url" not in body


def test_route_returns_no_link_when_source_is_narrowed_out(monkeypatch):
    monkeypatch.setenv("KB_PHONE_LINK_SOURCES", "OPENATM")
    status, body = _route(_db("SHARON_STARIKA"))
    assert status == 200 and body == {"url": None}
