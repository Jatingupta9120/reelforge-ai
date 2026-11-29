from datetime import datetime, timedelta, timezone
from pathlib import Path

from autopilot.config import Config
from autopilot.env import Secrets, parse_dotenv
from autopilot.platforms import LONG, SHORT, CopyContext, ManualPublisher, PostJob, all_platforms, get
from autopilot.policy import Policy
from autopilot.publish import PublishService
from autopilot.schema import validate
from autopilot.util import write_json


def cfg(**over):
    c = Config.load(Path("/nonexistent"))
    for k, v in over.items():
        node = c.data
        parts = k.split(".")
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = v
    return c


def test_every_platform_fallback_copy_is_schema_valid():
    ctx_sents = [(0, "Remote job ke liye GitHub profile strong hona chahiye."), (1, "Daily commit karo.")]
    for key in all_platforms():
        p = get(key)
        for kind in p.kinds:
            copy = p.fallback_copy(CopyContext(kind, "GitHub profile strong rakho", ctx_sents, {},
                                               ["#a", "#b", "#c", "#d", "#e", "#f"]))
            errs = [e for e in validate(copy, p.schema(kind)) if "minItems" not in e]
            assert errs == [], (key, kind, errs)
            assert isinstance(p.caption(kind, copy, {"links": {}}), str)


def test_youtube_short_title_gets_shorts_tag():
    yt = get("youtube")
    assert yt.title(SHORT, {"title": "GitHub tips"}).endswith("#Shorts")
    assert "#Shorts" not in yt.title(LONG, {"title": "GitHub tips"})


def test_dotenv_parsing():
    env = parse_dotenv('A=1\n# c\nexport B="two words"\nC=x # comment\n')
    assert env == {"A": "1", "B": "two words", "C": "x"}


def test_policy_rules():
    pol = Policy(cfg())
    assert pol.copy_problems("instagram", "Tag a friend who needs this")
    assert pol.copy_problems("x", "#a #b #c") and not pol.copy_problems("x", "#a")
    assert pol.duplicate_problems({"a": "same words here today", "b": "same words here today"})
    t = datetime(2026, 12, 1, 19, 30, tzinfo=timezone.utc)
    assert pol.schedule_problems("youtube", t, [t - timedelta(minutes=30)])


class FakeHttp:
    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        self.calls.append(url)
        raise AssertionError("no network call expected")

    get = put = post


def _job(tmp_path, platform="youtube"):
    vd = tmp_path / "out" / "vid"
    day = vd / "package" / "2026-12-01"
    day.mkdir(parents=True)
    (day / "clip.mp4").write_bytes(b"x")
    write_json(vd / "approvals.json", {"copy": "abc"})
    return PostJob(id=f"vid:clip_01:{platform}", platform=platform, kind=SHORT,
                   scheduled_at=datetime.now(timezone.utc) + timedelta(days=1), caption="hi",
                   copy={"title": "t"}, video=day / "clip.mp4", day_dir=day)


def test_manual_mode_never_calls_apis(tmp_path):
    http = FakeHttp()
    svc = PublishService(cfg(**{"publishing.mode": "manual"}),
                         secrets=Secrets({"YOUTUBE_CLIENT_ID": "a", "YOUTUBE_CLIENT_SECRET": "b",
                                          "YOUTUBE_REFRESH_TOKEN": "c"}), http=http)
    job = _job(tmp_path)
    plan = svc.plan([job])
    assert plan and plan[0][2] is None and isinstance(plan[0][1], ManualPublisher)
    assert svc.run([job], yes=True) == []
    assert http.calls == []


def test_scheduled_mode_uses_api_only_where_platform_supports_it(tmp_path):
    secrets = Secrets({"YOUTUBE_CLIENT_ID": "a", "YOUTUBE_CLIENT_SECRET": "b", "YOUTUBE_REFRESH_TOKEN": "c",
                       "INSTAGRAM_USER_ID": "1", "INSTAGRAM_ACCESS_TOKEN": "t"})
    svc = PublishService(cfg(**{"publishing.mode": "scheduled"}), secrets=secrets, http=FakeHttp())
    yt = _job(tmp_path)
    ig = PostJob(**{**yt.__dict__, "id": "vid:clip_01:instagram", "platform": "instagram"})
    modes = {j.platform: m for j, _, m, _ in svc.plan([yt, ig])}
    assert modes == {"youtube": "scheduled", "instagram": None}   # IG API can only post instantly


def test_unapproved_jobs_are_skipped(tmp_path):
    job = _job(tmp_path)
    (job.day_dir.parent.parent / "approvals.json").unlink()
    assert PublishService(cfg(), secrets=Secrets({}), http=FakeHttp()).plan([job]) == []


def test_shorts_tag_does_not_count_as_hashtag():
    pol = Policy(cfg())
    assert not pol.copy_problems("youtube", "Title #Shorts\n#a #b #c #d #e")
    assert pol.copy_problems("youtube", "#a #b #c #d #e #f")
