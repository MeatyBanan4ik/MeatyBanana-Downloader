"""Shared fallback that serves age-restricted TikTok posts through a public mirror."""

from __future__ import annotations

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import ExtractorError, determine_ext, int_or_none, traverse_obj, url_or_none

MIRROR_API = "https://www.tikwm.com/api/"


class TikTokMirrorMixin(InfoExtractor):
    """Rebuild a post from the mirror API when TikTok itself demands a login."""

    def _extract_from_mirror(self, url: str, video_id: str) -> dict[str, object]:
        response = self._download_json(
            MIRROR_API,
            video_id,
            note="Downloading mirror metadata",
            query={"url": url, "hd": "1"},
        )
        if traverse_obj(response, ("code", {int})) != 0:
            raise ExtractorError(
                traverse_obj(response, ("msg", {str})) or "Mirror rejected the request",
                video_id=video_id,
                expected=True,
            )
        data = traverse_obj(response, ("data", {dict})) or {}
        description = traverse_obj(data, ("title", {str})) or None

        images = traverse_obj(data, ("images", ..., {url_or_none}))
        if images:
            return self._mirror_image_playlist(images, video_id, description)

        media_url = traverse_obj(data, (("hdplay", "play", "wmplay"), {url_or_none}), get_all=False)
        if not media_url:
            raise ExtractorError(
                "Mirror returned no playable media", video_id=video_id, expected=True
            )
        return {
            "id": video_id,
            "title": description or f"TikTok video {video_id}",
            "description": description,
            "url": media_url,
            "ext": "mp4",
            "duration": traverse_obj(data, ("duration", {int_or_none})),
            "thumbnail": traverse_obj(
                data, (("origin_cover", "cover"), {url_or_none}), get_all=False
            ),
            "uploader": traverse_obj(data, ("author", "unique_id", {str})),
            "http_headers": {"Referer": "https://www.tiktok.com/"},
        }

    def _mirror_image_playlist(
        self, images: list[str], video_id: str, description: str | None
    ) -> dict[str, object]:
        entries = [
            {
                "id": f"{video_id}-{index:03d}",
                "title": f"TikTok photo {index}",
                "description": description,
                "url": image_url,
                "ext": determine_ext(image_url, default_ext="jpg"),
                "thumbnail": image_url,
                "http_headers": {"Referer": "https://www.tiktok.com/"},
            }
            for index, image_url in enumerate(images, start=1)
        ]
        return self.playlist_result(
            entries,
            playlist_id=video_id,
            playlist_title=f"TikTok photo post {video_id}",
            playlist_description=description,
        )
