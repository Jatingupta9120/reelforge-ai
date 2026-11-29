"""LinkedIn: one story-style text post for the long video (Posts API)."""
from __future__ import annotations

from .base import LONG, Field, Platform, PostJob, PublishResult, Publisher, tags_line
from ._common import join_blocks
from .registry import register


class LinkedInPublisher(Publisher):
    required_env = ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_AUTHOR_URN")
    env_help = "LinkedIn developer app with 'Share on LinkedIn' (w_member_social). Author URN like urn:li:person:XXXX."

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        r = self.http.post("https://api.linkedin.com/rest/posts", json={
            "author": self.secrets.get("LINKEDIN_AUTHOR_URN"), "commentary": job.caption, "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False},
            headers={"Authorization": f"Bearer {self.secrets.get('LINKEDIN_ACCESS_TOKEN')}",
                     "LinkedIn-Version": str(self.cfg.get("publishing.linkedin_version", "202411")),
                     "X-Restli-Protocol-Version": "2.0.0"})
        return self.result(job, remote_id=r.headers.get("x-restli-id", ""), message="post published")


@register
class LinkedIn(Platform):
    key = "linkedin"
    label = "LinkedIn"
    kinds = (LONG,)
    posts_video = False   # text post linking to the YouTube video
    publisher_cls = LinkedInPublisher

    def fields(self, kind: str) -> list[Field]:
        return [Field("post", "story-style post: personal hook line, 3-6 short paragraphs of lessons from the video, "
                              "a question at the end. English (or light Hinglish), professional tone", 2600),
                Field("hashtags", "3-5 hashtags", is_list=True, min_items=3, max_items=5, max_chars=40, grounded=False)]

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        link = (creator.get("links") or {}).get("youtube", "")
        return join_blocks(copy.get("post", ""), f"Full video: {link}" if link else "", tags_line(copy.get("hashtags", [])))
