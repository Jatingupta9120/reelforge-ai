"""Facebook Page Reels. Upload is binary (no public URL needed)."""
from __future__ import annotations

from .base import DRAFT, LIVE, SCHEDULED, SHORT, Field, Platform, PostJob, PublishResult, Publisher, tags_line
from ._common import hashtags_field, join_blocks, location_line
from ._meta import graph
from .registry import register


class FacebookPublisher(Publisher):
    modes = frozenset({DRAFT, SCHEDULED, LIVE})
    required_env = ("FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN")
    env_help = "Meta developer app > Page access token with pages_manage_posts + publish_video."

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        base, token = graph(self.cfg), self.secrets.get("FACEBOOK_PAGE_ACCESS_TOKEN")
        page = self.secrets.get("FACEBOOK_PAGE_ID")
        start = self.http.post(f"{base}/{page}/video_reels",
                               data={"upload_phase": "start", "access_token": token}).json()
        vid = start["video_id"]
        size = job.video.stat().st_size
        with open(job.video, "rb") as f:
            self.http.post(start["upload_url"], data=f, timeout=3600,
                           headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
        finish = {"upload_phase": "finish", "video_id": vid, "description": job.caption, "access_token": token,
                  "video_state": {DRAFT: "DRAFT", SCHEDULED: "SCHEDULED", LIVE: "PUBLISHED"}[mode]}
        if mode == SCHEDULED:   # Facebook needs 10 min .. 29 days ahead
            finish["scheduled_publish_time"] = str(int(job.scheduled_at.timestamp()))
        self.http.post(f"{base}/{page}/video_reels", data=finish)
        return self.result(job, remote_id=vid, message=f"reel uploaded as {mode} (review it in Meta Business Suite)")


@register
class Facebook(Platform):
    key = "facebook"
    label = "Facebook Reel"
    kinds = (SHORT,)
    publisher_cls = FacebookPublisher

    def fields(self, kind: str) -> list[Field]:
        return [Field("on_screen_hook", "hook for the first second, max 8 words, worded differently from Instagram", 60),
                Field("caption", "short caption, slightly more explanatory than Instagram, ends with a question", 1000),
                hashtags_field(3, 5)]

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        return join_blocks(copy.get("caption", ""), tags_line(copy.get("hashtags", [])), location_line(creator))
