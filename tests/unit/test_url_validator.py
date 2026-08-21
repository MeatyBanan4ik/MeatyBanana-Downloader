import pytest

from src.domain import InvalidUrlError, UnsupportedResourceError
from src.services.url_validator import RedirectResponse, UrlValidator


async def public_resolver(_hostname: str) -> set[str]:
    return {"8.8.8.8"}


@pytest.mark.asyncio
async def test_accepts_instagram_post() -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve("https://www.instagram.com/p/ABC123/?utm_source=test#fragment")

    assert result == "https://www.instagram.com/p/ABC123/?utm_source=test"


@pytest.mark.asyncio
async def test_accepts_tiktok_video() -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve("https://www.tiktok.com/@author/video/123456789")

    assert result.endswith("/@author/video/123456789")


@pytest.mark.asyncio
async def test_accepts_tiktok_photo_post() -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve("https://www.tiktok.com/@author/photo/123456789")

    assert result.endswith("/@author/photo/123456789")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "platform"),
    [
        ("https://www.youtube.com/shorts/AbC_123-xy", "youtube"),
        ("https://www.facebook.com/reel/123456789", "facebook"),
        ("https://www.facebook.com/author/posts/123456789", "facebook"),
        ("https://www.facebook.com/watch/?v=123456789", "facebook"),
    ],
)
async def test_accepts_youtube_shorts_and_facebook(url: str, platform: str) -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve(url)

    assert validator.platform_for_url(result) == platform


@pytest.mark.asyncio
async def test_safely_resolves_facebook_short_link() -> None:
    async def redirect(url: str) -> RedirectResponse:
        assert url == "https://fb.watch/abc/"
        return RedirectResponse(302, "https://www.facebook.com/reel/123")

    validator = UrlValidator(resolver=public_resolver, redirect_requester=redirect)

    assert await validator.resolve("https://fb.watch/abc/") == ("https://www.facebook.com/reel/123")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://localhost/x",
        "https://instagram.com.evil.example/p/abc",
        "https://user:pass@instagram.com/p/abc",
        "https://instagram.com:8080/p/abc",
    ],
)
async def test_rejects_untrusted_url(url: str) -> None:
    validator = UrlValidator(resolver=public_resolver)

    with pytest.raises(InvalidUrlError):
        await validator.resolve(url)


@pytest.mark.asyncio
async def test_rejects_private_dns_result() -> None:
    async def private_resolver(_hostname: str) -> set[str]:
        return {"127.0.0.1"}

    validator = UrlValidator(resolver=private_resolver)

    with pytest.raises(InvalidUrlError):
        await validator.resolve("https://instagram.com/p/abc")


@pytest.mark.asyncio
async def test_safely_resolves_short_link() -> None:
    async def redirect(url: str) -> RedirectResponse:
        assert url == "https://vm.tiktok.com/short/"
        return RedirectResponse(302, "https://www.tiktok.com/@author/video/123")

    validator = UrlValidator(resolver=public_resolver, redirect_requester=redirect)

    result = await validator.resolve("https://vm.tiktok.com/short/")

    assert result == "https://www.tiktok.com/@author/video/123"


@pytest.mark.asyncio
async def test_rejects_profile_instead_of_publication() -> None:
    validator = UrlValidator(resolver=public_resolver)

    with pytest.raises(UnsupportedResourceError):
        await validator.resolve("https://www.instagram.com/example/")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/stories/author/3212345678901234567/",
        "https://www.instagram.com/stories/highlights/18090946048123978/",
        "https://www.instagram.com/stories/author",
    ],
)
async def test_accepts_instagram_stories(url: str) -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve(url)

    assert validator.platform_for_url(result) == "instagram"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/stories/",
        "https://www.instagram.com/stories/author/3212345678901234567/extra",
    ],
)
async def test_rejects_links_that_are_not_a_story(url: str) -> None:
    validator = UrlValidator(resolver=public_resolver)

    with pytest.raises(UnsupportedResourceError):
        await validator.resolve(url)


@pytest.mark.asyncio
async def test_expands_instagram_highlight_share_link() -> None:
    validator = UrlValidator(resolver=public_resolver)

    result = await validator.resolve(
        "https://www.instagram.com/s/aGlnaGxpZ2h0OjEyMzQ1Njc4OQ?igsh=abcdef"
    )

    assert result == "https://www.instagram.com/stories/highlights/123456789/"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/s/bm90LWEtaGlnaGxpZ2h0",
        "https://www.instagram.com/s/%%%",
    ],
)
async def test_rejects_share_links_without_a_highlight(url: str) -> None:
    validator = UrlValidator(resolver=public_resolver)

    with pytest.raises((UnsupportedResourceError, InvalidUrlError)):
        await validator.resolve(url)
