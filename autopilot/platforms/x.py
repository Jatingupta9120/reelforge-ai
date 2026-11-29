"""X (Twitter): text posts via API v2 (OAuth 2.0 user token, tweet.write).
Video upload to X is not automated: attach the clip by hand if you want it."""
from __future__ import annotations

from .base import LONG, SHORT, Field, Platform, PostJob, PublishResult, Publisher
from .registry import register

API = "https://api.x.com/2"


class XPublisher(Publisher):
    required_env = ("X_CLIENT_ID",)
    optional_env = {"X_CLIENT_SECRET": "only for a confidential client",
                    "X_REFRESH_TOKEN": "first refresh token (offline.access); later ones are stored in .secrets/"}
    env_help = "developer.x.com > app with OAuth 2.0 (scopes tweet.read tweet.write users.read offline.access)."

    def blocker(self, job: PostJob) -> str | None:
        if b := super().blocker(job):
            return b
        if not (self.tokens.load("x").get("refresh_token") or self.secrets.get("X_REFRESH_TOKEN")):
            return "missing X_REFRESH_TOKEN"
        return None

    def access_token(self) -> str:
        stored = self.tokens.load("x")
        refresh = stored.get("refresh_token") or self.secrets.get("X_REFRESH_TOKEN")
        auth = None
        if secret := self.secrets.get("X_CLIENT_SECRET"):
            auth = (self.secrets.get("X_CLIENT_ID"), secret)
        r = self.http.post(f"{API}/oauth2/token", auth=auth, data={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": self.secrets.get("X_CLIENT_ID")}).json()
        self.tokens.save("x", {"refresh_token": r.get("refresh_token", refresh)})   # X rotates refresh tokens
        return r["access_token"]

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        headers = {"Authorization": f"Bearer {self.access_token()}"}
        posts = job.copy.get("posts") or [job.copy.get("post", job.caption)]
        first = prev = None
        for text in posts:
            body = {"text": text, **({"reply": {"in_reply_to_tweet_id": prev}} if prev else {})}
            prev = self.http.post(f"{API}/tweets", json=body, headers=headers).json()["data"]["id"]
            first = first or prev
        return self.result(job, remote_id=first or "", url=f"https://x.com/i/status/{first}",
                           message=f"{len(posts)} post(s) published (text only)")


@register
class X(Platform):
    key = "x"
    label = "X"
    kinds = (SHORT, LONG)
    posts_video = False
    publisher_cls = XPublisher

    def fields(self, kind: str) -> list[Field]:
        if kind == LONG:
            return [Field("posts", "a 3-5 post thread, punchy; each post max 270 chars",
                          is_list=True, min_items=3, max_items=5, max_chars=270)]
        return [Field("post", "one sharp opinion or insight from this clip, max 270 chars, no hashtags spam", 270)]

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        if kind == LONG:
            return "\n\n---\n\n".join(copy.get("posts", []))
        return copy.get("post", "")
