"""Threads: one insight per clip (text post); a 3-5 post thread for the long video."""
from __future__ import annotations

from .base import LONG, SHORT, Field, Platform, PostJob, PublishResult, Publisher
from ._common import poll
from .registry import register

API = "https://graph.threads.net/v1.0"


class ThreadsPublisher(Publisher):
    required_env = ("THREADS_USER_ID", "THREADS_ACCESS_TOKEN")
    env_help = "Meta developer app > Threads API > user id + long-lived token (threads_content_publish)."

    def _post(self, text: str, reply_to: str | None = None) -> str:
        token, uid = self.secrets.get("THREADS_ACCESS_TOKEN"), self.secrets.get("THREADS_USER_ID")
        data = {"media_type": "TEXT", "text": text, "access_token": token}
        if reply_to:
            data["reply_to_id"] = reply_to
        cid = self.http.post(f"{API}/{uid}/threads", data=data).json()["id"]
        poll(lambda: self.http.get(f"{API}/{cid}", params={"fields": "status", "access_token": token})
             .json().get("status", "FINISHED"), done={"FINISHED", "PUBLISHED"}, failed={"ERROR", "EXPIRED"}, every=2)
        return self.http.post(f"{API}/{uid}/threads_publish", data={"creation_id": cid, "access_token": token}).json()["id"]

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        posts = job.copy.get("posts") or [job.copy.get("post", job.caption)]
        first = prev = self._post(posts[0])
        for text in posts[1:]:
            prev = self._post(text, reply_to=prev)
        return self.result(job, remote_id=first, message=f"{len(posts)} post(s) published")


@register
class Threads(Platform):
    key = "threads"
    label = "Threads"
    kinds = (SHORT, LONG)
    posts_video = False
    publisher_cls = ThreadsPublisher

    def fields(self, kind: str) -> list[Field]:
        if kind == LONG:
            return [Field("posts", "a 3-5 post thread; post 1 is the hook; each post max 500 chars",
                          is_list=True, min_items=3, max_items=5, max_chars=500)]
        return [Field("post", "one opinion or insight from this clip, conversational, may end with a question", 500)]

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        if kind == LONG:
            return "\n\n---\n\n".join(copy.get("posts", []))
        return copy.get("post", "")
