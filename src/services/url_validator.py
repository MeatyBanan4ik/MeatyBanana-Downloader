from __future__ import annotations

import asyncio
import base64
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp

from src.domain import (
    InvalidUrlError,
    PostUnavailableError,
    TemporaryPlatformError,
    UnsupportedResourceError,
)

Resolver = Callable[[str], Awaitable[set[str]]]
RedirectRequester = Callable[[str], Awaitable["RedirectResponse"]]

INSTAGRAM_HOSTS = frozenset({"instagram.com", "www.instagram.com", "instagr.am"})
TIKTOK_HOSTS = frozenset(
    {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}
)
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})
FACEBOOK_HOSTS = frozenset(
    {"facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com", "fb.watch"}
)
SHORT_HOSTS = frozenset({"instagr.am", "vm.tiktok.com", "vt.tiktok.com", "youtu.be", "fb.watch"})
INSTAGRAM_PATH = re.compile(r"^/(?:p|reel|reels|tv)/[^/?#]+")
INSTAGRAM_SHARE_PATH = re.compile(r"^/share/(?:p|reel)/[^/?#]+")
# /stories/<author>, /stories/<author>/<id> and /stories/highlights/<id>.
INSTAGRAM_STORY_PATH = re.compile(r"^/stories/[^/?#]+(?:/\d+)?/?$")
# The share button of a highlight hands out /s/<base64> instead of a story path.
INSTAGRAM_SHORT_STORY_PATH = re.compile(r"^/s/([A-Za-z0-9_-]+)/?$")
INSTAGRAM_HIGHLIGHT_PAYLOAD = re.compile(r"^highlight:(\d+)$")
TIKTOK_PATH = re.compile(r"^/@[^/]+/(?:video|photo)/\d+")
YOUTUBE_SHORTS_PATH = re.compile(r"^/shorts/[A-Za-z0-9_-]+")
FACEBOOK_PATH = re.compile(
    r"^/(?:reel/\d+|watch/?|[^/]+/(?:posts|videos)/[^/?#]+|share/(?:r|v|p)/[^/?#]+)"
)


@dataclass(frozen=True, slots=True)
class RedirectResponse:
    status: int
    location: str | None


async def _default_resolver(hostname: str) -> set[str]:
    loop = asyncio.get_running_loop()
    try:
        records = await loop.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise TemporaryPlatformError from exc
    return {record[4][0] for record in records}


async def _default_redirect_request(url: str) -> RedirectResponse:
    timeout = aiohttp.ClientTimeout(total=10)
    headers = {"Range": "bytes=0-0", "User-Agent": "social-media-telegram-bot/0.1"}
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, allow_redirects=False, headers=headers) as response:
                return RedirectResponse(response.status, response.headers.get("Location"))
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise TemporaryPlatformError from exc


class UrlValidator:
    def __init__(
        self,
        *,
        resolver: Resolver = _default_resolver,
        redirect_requester: RedirectRequester = _default_redirect_request,
        max_redirects: int = 5,
    ) -> None:
        self._resolver = resolver
        self._redirect_requester = redirect_requester
        self._max_redirects = max_redirects

    async def resolve(self, raw_url: str) -> str:
        current = self._normalize(raw_url)
        platform = self._platform(urlsplit(current).hostname or "")
        await self._assert_public_host(urlsplit(current).hostname or "")

        if not self._requires_redirect_resolution(current):
            self._assert_publication_path(current)
            return current

        for _ in range(self._max_redirects + 1):
            response = await self._redirect_requester(current)
            if response.status not in {301, 302, 303, 307, 308}:
                if response.status >= 400:
                    raise PostUnavailableError
                self._assert_publication_path(current)
                return current
            if not response.location:
                raise InvalidUrlError
            next_url = self._normalize(urljoin(current, response.location))
            next_host = urlsplit(next_url).hostname or ""
            if self._platform(next_host) != platform:
                raise InvalidUrlError
            await self._assert_public_host(next_host)
            current = next_url
            if not self._requires_redirect_resolution(current):
                self._assert_publication_path(current)
                return current
        raise InvalidUrlError

    def preview(self, raw_url: str) -> str:
        """Validate inline input without network access; full checks run after selection."""
        current = self._normalize(raw_url)
        if not self._requires_redirect_resolution(current):
            self._assert_publication_path(current)
        return current

    def platform_for_url(self, url: str) -> str:
        return self._platform(urlsplit(url).hostname or "")

    @staticmethod
    def _normalize(raw_url: str) -> str:
        value = raw_url.strip()
        if not value or any(character.isspace() for character in value):
            raise InvalidUrlError
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as exc:
            raise InvalidUrlError from exc
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise InvalidUrlError
        if parsed.username or parsed.password or (port and port not in {80, 443}):
            raise InvalidUrlError
        hostname = parsed.hostname.rstrip(".").lower()
        UrlValidator._platform(hostname)
        share_target = UrlValidator._instagram_share_target(hostname, parsed.path)
        if share_target is not None:
            return share_target
        netloc = hostname if port is None else f"{hostname}:{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path or "/", parsed.query, ""))

    @staticmethod
    def _instagram_share_target(hostname: str, path: str) -> str | None:
        """Expand /s/<base64>: Instagram hides a highlight id there instead of a story path."""
        if hostname not in INSTAGRAM_HOSTS:
            return None
        match = INSTAGRAM_SHORT_STORY_PATH.match(path)
        if match is None:
            return None
        payload = match.group(1)
        try:
            decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        highlight = INSTAGRAM_HIGHLIGHT_PAYLOAD.match(decoded)
        if highlight is None:
            return None
        return f"https://www.instagram.com/stories/highlights/{highlight.group(1)}/"

    @staticmethod
    def _platform(hostname: str) -> str:
        if hostname in INSTAGRAM_HOSTS:
            return "instagram"
        if hostname in TIKTOK_HOSTS:
            return "tiktok"
        if hostname in YOUTUBE_HOSTS:
            return "youtube"
        if hostname in FACEBOOK_HOSTS:
            return "facebook"
        raise InvalidUrlError

    @staticmethod
    def _requires_redirect_resolution(url: str) -> bool:
        parsed = urlsplit(url)
        hostname = parsed.hostname or ""
        return (
            hostname in SHORT_HOSTS
            or (hostname in TIKTOK_HOSTS and parsed.path.startswith("/t/"))
            or bool(INSTAGRAM_SHARE_PATH.match(parsed.path))
            or (
                hostname in FACEBOOK_HOSTS
                and (hostname == "fb.watch" or parsed.path.startswith("/share/"))
            )
        )

    @staticmethod
    def _assert_publication_path(url: str) -> None:
        parsed = urlsplit(url)
        hostname = parsed.hostname or ""
        if hostname in INSTAGRAM_HOSTS and (
            INSTAGRAM_PATH.match(parsed.path) or INSTAGRAM_STORY_PATH.match(parsed.path)
        ):
            return
        if hostname in TIKTOK_HOSTS and TIKTOK_PATH.match(parsed.path):
            return
        if hostname in YOUTUBE_HOSTS and (
            YOUTUBE_SHORTS_PATH.match(parsed.path)
            or (hostname == "youtu.be" and parsed.path.strip("/"))
        ):
            return
        if hostname in FACEBOOK_HOSTS and FACEBOOK_PATH.match(parsed.path):
            return
        raise UnsupportedResourceError

    async def _assert_public_host(self, hostname: str) -> None:
        addresses = await self._resolver(hostname)
        if not addresses:
            raise TemporaryPlatformError
        for raw_address in addresses:
            try:
                address = ipaddress.ip_address(raw_address)
            except ValueError as exc:
                raise InvalidUrlError from exc
            if not address.is_global:
                raise InvalidUrlError
