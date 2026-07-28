from __future__ import annotations

from typing import ClassVar

from yt_dlp.extractor.tiktok import TikTokIE
from yt_dlp.utils import ExtractorError

from yt_dlp_plugins.extractor.tiktok_mirror import MIRROR_API, TikTokMirrorMixin


class TikTokAgeGateIE(TikTokMirrorMixin, TikTokIE):  # type: ignore[misc]
    """Serve age-restricted TikTok posts through a mirror instead of demanding a login.

    TikTok answers the age gate only after the webpage request, and that request is itself
    rate-limited, so the mirror also covers the transient failures on the way to the gate.
    """

    IE_NAME = "tiktok:agegate"
    # Inherits the built-in _VALID_URL; plugins take precedence over the extractor they wrap.
    _TESTS: ClassVar[list[dict[str, object]]] = []

    def _real_extract(self, url: str) -> dict[str, object]:
        try:
            return super()._real_extract(url)
        except ExtractorError as error:
            self.report_warning(f"{error}; retrying through the {MIRROR_API} mirror")
            try:
                return self._extract_from_mirror(url, self._match_id(url))
            except ExtractorError:
                # The mirror adds nothing for posts TikTok itself could not serve.
                raise error from None
