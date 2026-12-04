"""Pick a lesson's public link for the "Open on phone" QR code, and draw the code.

The QR code is only ever a link the phone could open without this app: the
lesson's own MP3 or page on the publisher's free website. Anything that needs
our storage (S3 keys, presigned URLs), our network (tailnet, localhost) or a
login at the publisher (paywalled courses, private training videos) is never
encoded, because a QR code is easy to photograph and pass on.

Whether a URL is free to share is a property of the source, not of the URL, so
sources are allowlisted by name. ``document_source.public`` is not used for
this: it controls who may see a lesson inside the app, and some sources marked
public there (Feldenkrais Project) are paywalled at the publisher, while some
marked private (Feldenkrais Manhattan) carry private YouTube links.
"""

from __future__ import annotations

import ipaddress
import os
from urllib.parse import parse_qsl, quote, urlsplit

# Sources whose lesson audio and pages are free on the publisher's own site.
DEFAULT_PUBLIC_LINK_SOURCES = frozenset({
    "SHARON_STARIKA",      # sharonstarika.com, free MP3s
    "OPENATM",             # openatm.org, free MP3s
    "FELDENKRAIS_UK",      # public Podbean podcast
    "MOVEMENT_EDUCATORS",  # movement-educators.com free resources page
    "RYAN_NAGY",           # ryannagy.com free lessons
})

# Sources named *_YOUTUBE are crawls of public YouTube channels; only their
# YouTube links qualify.
YOUTUBE_SOURCE_SUFFIX = "_YOUTUBE"
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})

AUDIO_EXTENSIONS = (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav")

# Query parameters that mark a URL as signed or carrying a credential.
_SECRET_PARAMS = ("signature", "x-amz-", "expires", "token", "key", "sig", "auth",
                  "policy", "key-pair-id", "session")
_PRIVATE_HOST_SUFFIXES = (".ts.net", ".local", ".localhost", ".internal", ".lan",
                          ".amazonaws.com", ".cloudfront.net")


def public_link_sources() -> frozenset[str]:
    """The allowlist, overridable per deployment with KB_PHONE_LINK_SOURCES (comma separated)."""
    configured = os.environ.get("KB_PHONE_LINK_SOURCES")
    if configured is None:
        return DEFAULT_PUBLIC_LINK_SOURCES
    return frozenset(name.strip() for name in configured.split(",") if name.strip())


def is_shareable_url(url) -> bool:
    """True when the URL is a plain public web address with nothing secret in it."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    host = parts.hostname.lower().rstrip(".")
    if host == "localhost" or "." not in host or host.endswith(_PRIVATE_HOST_SUFFIXES):
        return False
    try:
        ipaddress.ip_address(host)
        return False  # bare IPs are private networks or tailnet addresses in practice
    except ValueError:
        pass
    for name, _ in parse_qsl(parts.query, keep_blank_values=True):
        lowered = name.lower()
        if any(lowered == p or lowered.startswith(p) for p in _SECRET_PARAMS):
            return False
    return True


def _is_youtube(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower() in YOUTUBE_HOSTS


def _youtube_url(metadata: dict) -> str | None:
    yt = metadata.get("youtube")
    if isinstance(yt, str):
        return yt
    if isinstance(yt, dict):
        for field in ("url", "webpage_url", "watch_url"):
            if isinstance(yt.get(field), str):
                return yt[field]
        video_id = yt.get("video_id") or yt.get("id")
        if isinstance(video_id, str) and video_id:
            return f"https://www.youtube.com/watch?v={video_id}"
    return None


def select_phone_link(document: dict, source_name: str | None) -> dict | None:
    """The public link to put in the lesson's QR code, or None.

    Precedence: the lesson's direct audio file (plays in the phone's browser and
    keeps playing with the screen off), then its YouTube video, then its page on
    the publisher's site. Returns {"url", "kind"} with kind "audio", "video" or
    "page".
    """
    if not document or not source_name:
        return None
    name = source_name.strip()
    youtube_only = name.upper().endswith(YOUTUBE_SOURCE_SUFFIX)
    if not youtube_only and name not in public_link_sources():
        return None

    metadata = document.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    scraper = metadata.get("scraper") if isinstance(metadata.get("scraper"), dict) else {}
    source_url = document.get("source_url")

    candidates: list[tuple[str, object]] = []
    if not youtube_only:
        candidates.append(("audio", scraper.get("audio_url")))
        if isinstance(source_url, str) and urlsplit(source_url).path.lower().endswith(AUDIO_EXTENSIONS):
            candidates.append(("audio", source_url))
    candidates.append(("video", _youtube_url(metadata)))
    if isinstance(source_url, str) and _is_youtube(source_url):
        candidates.append(("video", source_url))
    elif not youtube_only:
        candidates.append(("page", source_url))
        candidates.append(("page", scraper.get("page_url") or scraper.get("url")))

    for kind, url in candidates:
        if not is_shareable_url(url):
            continue
        if youtube_only and not _is_youtube(url):
            continue
        # Escape spaces and the like (OpenATM file names have them) so phone
        # cameras read the whole URL; existing %-escapes are kept.
        return {"url": quote(url.strip(), safe=":/?&=#%~+@!$'()*,;[]"), "kind": kind}
    return None


def qr_svg(url: str) -> str | None:
    """The URL as an inline SVG QR code, drawn locally (no outside service sees it).

    Returns None when the optional `segno` package is missing.
    """
    try:
        import segno
    except ImportError:
        return None
    return segno.make(url, error="m").svg_inline(scale=5, border=2, dark="#111", light="#fff")
