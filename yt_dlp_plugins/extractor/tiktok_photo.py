from __future__ import annotations

from yt_dlp.extractor.tiktok import TikTokBaseIE
from yt_dlp.utils import ExtractorError, determine_ext, traverse_obj, url_or_none

from yt_dlp_plugins.extractor.tiktok_mirror import MIRROR_API, TikTokMirrorMixin


class TikTokPhotoIE(TikTokMirrorMixin, TikTokBaseIE):
    """Extract every image from a public TikTok photo post."""

    IE_NAME = "tiktok:photo"
    _VALID_URL = (
        r"https?://(?:www\.|m\.)?tiktok\.com/"
        r"@(?P<user_id>[\w.-]+)/photo/(?P<id>\d+)"
    )

    def _real_extract(self, url: str) -> dict[str, object]:
        video_id, _user_id = self._match_valid_url(url).group("id", "user_id")
        try:
            return self._extract_photo_post(url)
        except ExtractorError as error:
            # Age gates, login walls and IP blocks all end up here; the mirror ignores them.
            self.report_warning(f"{error}; retrying through the {MIRROR_API} mirror")
            try:
                return self._extract_from_mirror(url, video_id)
            except ExtractorError:
                raise error from None

    def _extract_photo_post(self, url: str) -> dict[str, object]:
        video_id, user_id = self._match_valid_url(url).group("id", "user_id")
        webpage_url = self._create_url(user_id, video_id)
        post_data, status = self._extract_web_data_and_status(webpage_url, video_id)

        if status in (10216, 10222):
            self.raise_login_required(
                "You do not have permission to view this post. Log into an account that has access"
            )
        if not post_data or status != 0:
            raise ExtractorError(
                f"Photo post not available, status code {status}",
                video_id=video_id,
                expected=True,
            )

        description = traverse_obj(post_data, ("desc", {str})) or None
        images = traverse_obj(post_data, ("imagePost", "images", ..., {dict}))
        entries = []
        for index, image in enumerate(images, start=1):
            image_url = traverse_obj(
                image,
                ("imageURL", "urlList", ..., {url_or_none}),
                get_all=False,
            )
            if not image_url:
                continue
            entries.append(
                {
                    "id": f"{video_id}-{index:03d}",
                    "title": f"TikTok photo {index}",
                    "description": description,
                    "url": image_url,
                    "ext": determine_ext(image_url, default_ext="jpg"),
                    "thumbnail": image_url,
                    "width": traverse_obj(image, ("imageWidth", {int})),
                    "height": traverse_obj(image, ("imageHeight", {int})),
                    "http_headers": {"Referer": webpage_url},
                }
            )

        if not entries:
            raise ExtractorError(
                "TikTok photo post contains no downloadable images",
                video_id=video_id,
                expected=True,
            )

        return self.playlist_result(
            entries,
            playlist_id=video_id,
            playlist_title=f"TikTok photo post {video_id}",
            playlist_description=description,
        )
