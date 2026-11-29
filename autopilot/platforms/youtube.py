"""YouTube (long video + Shorts). Upload: YouTube Data API v3, resumable upload,
private + scheduled (publishAt) by default. Auth: `python run.py auth youtube`."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .base import DRAFT, LIVE, LONG, SCHEDULED, SHORT, Field, Platform, PostJob, PublishResult, Publisher, clamp, tags_line
from ._common import join_blocks, links_block
from .registry import register

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={id}"


class YouTubePublisher(Publisher):
    modes = frozenset({DRAFT, SCHEDULED, LIVE})
    required_env = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET")
    optional_env = {"YOUTUBE_REFRESH_TOKEN": "only if you did not run `python run.py auth youtube`"}
    env_help = ("Google Cloud console > APIs > enable 'YouTube Data API v3' > OAuth client (Desktop app). "
                "Then run: python run.py auth youtube")

    def blocker(self, job: PostJob) -> str | None:
        if b := super().blocker(job):
            return b
        if not self._refresh_token():
            return "no refresh token: run `python run.py auth youtube`"
        if not job.video or not job.video.exists():
            return f"video file missing: {job.video}"
        return None

    def _refresh_token(self) -> str:
        return self.tokens.load("youtube").get("refresh_token") or self.secrets.get("YOUTUBE_REFRESH_TOKEN")

    def access_token(self) -> str:
        r = self.http.post(TOKEN_URL, data={
            "client_id": self.secrets.get("YOUTUBE_CLIENT_ID"),
            "client_secret": self.secrets.get("YOUTUBE_CLIENT_SECRET"),
            "refresh_token": self._refresh_token(), "grant_type": "refresh_token"})
        return r.json()["access_token"]

    def publish(self, job: PostJob, mode: str) -> PublishResult:
        creator = self.cfg.section("creator")
        p: YouTube = self.platform  # type: ignore[assignment]
        token = self.access_token()
        # draft = private (you publish in Studio); scheduled = private + publishAt
        status = {"privacyStatus": "public" if mode == LIVE else "private",
                  "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
        if mode == SCHEDULED:
            if job.scheduled_at <= datetime.now(timezone.utc) + timedelta(minutes=15):
                raise RuntimeError("scheduled time is in the past or too close; upload as draft instead")
            status["publishAt"] = job.scheduled_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = {"snippet": {"title": p.title(job.kind, job.copy), "description": p.description(job.kind, job.copy, creator),
                            "tags": job.copy.get("tags", [])[:15],
                            "categoryId": str(self.cfg.get("publishing.youtube_category_id", "27")),
                            "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
                "status": status}
        size = job.video.stat().st_size
        init = self.http.post(UPLOAD_URL, data=json.dumps(body), headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
        with open(job.video, "rb") as f:
            up = self.http.put(init.headers["Location"], data=f, timeout=3600,
                               headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4",
                                        "Content-Length": str(size)})
        vid = up.json()["id"]
        msg = f"uploaded as {status['privacyStatus']}" + (f", scheduled {status['publishAt']}" if "publishAt" in status else "")
        if job.kind == LONG and job.cover and job.cover.exists():
            with open(job.cover, "rb") as f:
                self.http.post(THUMB_URL.format(id=vid), data=f,
                               headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
            msg += ", thumbnail set"
        if job.copy.get("pinned_comment"):
            msg += ". Pin this comment yourself: " + job.copy["pinned_comment"]
        return self.result(job, remote_id=vid, url=f"https://youtu.be/{vid}", message=msg)


@register
class YouTube(Platform):
    key = "youtube"
    label = "YouTube"
    kinds = (LONG, SHORT)
    publisher_cls = YouTubePublisher

    def fields(self, kind: str) -> list[Field]:
        title_max = 50 if kind == SHORT else 59    # room for " #Shorts"
        return [
            Field("title", f"click-worthy title under {title_max} chars, main keyword early", title_max),
            Field("description", "2-4 short paragraphs; search keywords in the FIRST TWO LINES; no links "
                                 "(links are added automatically)", 1500),
            Field("hashtags", "exactly 5 hashtags", is_list=True, min_items=5, max_items=5, max_chars=40, grounded=False),
            Field("tags", "8-15 search tags (no #)", is_list=True, min_items=5, max_items=15, max_chars=40, grounded=False),
            *([Field("playlist", "suggested playlist name", 60, grounded=False)] if kind == LONG else []),
            Field("pinned_comment", "one question to pin as the first comment, to start discussion", 200),
        ]

    def guidance(self, kind: str) -> str:
        return "Searchable and clear. Shorts title is the hook." if kind == SHORT else "Searchable long-video title."

    def title(self, kind: str, copy: dict) -> str:
        t = clamp(copy.get("title", ""), 59 if kind == LONG else 50)
        return f"{t} #Shorts" if kind == SHORT and "#shorts" not in t.lower() else t

    def description(self, kind: str, copy: dict, creator: dict) -> str:
        return join_blocks(copy.get("description", ""), links_block(creator), tags_line(copy.get("hashtags", [])[:5]))

    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        settings = ("[Studio settings] Audience: Not made for kids · Category: Education · "
                    "Altered/synthetic content: No (only cleanup and cuts) · Playlist: " + copy.get("playlist", "-"))
        return join_blocks(f"TITLE: {self.title(kind, copy)}", self.description(kind, copy, creator),
                           "TAGS: " + ", ".join(copy.get("tags", [])),
                           f"PINNED COMMENT: {copy.get('pinned_comment', '')}", settings)
