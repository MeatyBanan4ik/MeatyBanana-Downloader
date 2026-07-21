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
