"""Instagram Reels. API posting needs a Creator/Business account linked to a
Facebook Page, plus a PUBLIC video URL (publishing.public_base_url).
Otherwise: post from the package folder or schedule in Meta Business Suite."""
from __future__ import annotations

from .base import SHORT, Field, Platform, PostJob, PublishResult, Publisher, tags_line
from ._common import hashtags_field, join_blocks, location_line
from ._meta import graph, wait_container
from .registry import register


class InstagramPublisher(Publisher):
    required_env = ("INSTAGRAM_USER_ID", "INSTAGRAM_ACCESS_TOKEN")
    env_help = "Meta developer app > Instagram Graph API > IG business account id + long-lived token."

    def blocker(self, job: PostJob) -> str | None:
        if b := super().blocker(job):
            return b
        if not self.cfg.get("platforms.instagram_is_professional"):
            return "Instagram must be a Creator/Business account linked to a Facebook Page"
        if not self.media.public_url(job.video):
            return "needs a public video URL: set publishing.public_base_url (or post via Meta Business Suite)"
        return None

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        base, token = graph(self.cfg), self.secrets.get("INSTAGRAM_ACCESS_TOKEN")
        uid = self.secrets.get("INSTAGRAM_USER_ID")
        params = {"media_type": "REELS", "video_url": self.media.public_url(job.video), "caption": job.caption,
                  "share_to_feed": "true", "access_token": token}
        if job.cover and (cover := self.media.public_url(job.cover)):
            params["cover_url"] = cover
        cid = self.http.post(f"{base}/{uid}/media", data=params).json()["id"]
        wait_container(self.http, base, cid, token)
        mid = self.http.post(f"{base}/{uid}/media_publish", data={"creation_id": cid, "access_token": token}).json()["id"]
        return self.result(job, remote_id=mid, message="reel published")


@register
class Instagram(Platform):
    key = "instagram"
    label = "Instagram Reel"
    kinds = (SHORT,)
    publisher_cls = InstagramPublisher

    def fields(self, kind: str) -> list[Field]:
        return [Field("on_screen_hook", "hook text for the first second, max 8 words", 60),
                Field("caption", "2-4 short lines that add value + end with a question or CTA (save/share/follow)", 1200),
                hashtags_field(3, 5)]

    def guidance(self, kind: str) -> str:
        return "Conversational, emoji sparingly, line breaks."

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        return join_blocks(copy.get("caption", ""), tags_line(copy.get("hashtags", [])), location_line(creator))
