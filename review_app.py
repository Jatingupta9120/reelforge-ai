"""Local review page (Streamlit). Started by the review gate; you can also run:
    streamlit run review_app.py -- out/<video> clips|copy
Nothing leaves your computer."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from autopilot.platforms import get as get_platform  # noqa: E402
from autopilot.stages.review import ReviewClips, ReviewCopy, approve, choose_hook  # noqa: E402
from autopilot.util import human_s, read_json, write_json  # noqa: E402

work, key = Path(sys.argv[1]), sys.argv[2]
st.set_page_config(page_title=f"Review {key}: {work.name}", layout="wide")
st.title(f"Review {key} · {work.name}")

for w in (read_json(work / "inspect.json", {}) or {}).get("warnings", []):
    st.warning(w)

if key == "clips":
    data = read_json(work / "clips.json")
    st.caption(f"Chosen by: {data['backend']}. Change start/end seconds or hooks, untick clips to drop them.")
    src = next((work / "source").glob("original.*"), None)
    keep = []
    for c in data["clips"]:
        with st.expander(f"{c['id']} · {human_s(c['start'])}-{human_s(c['end'])} · {c['duration']}s · score {c['score']}",
                         expanded=True):
            col1, col2 = st.columns([1, 1])
            with col1:
                if src:
                    st.video(str(src), start_time=int(c["start"]))
            with col2:
                use = st.checkbox("use this clip", True, key=f"use_{c['id']}")
                if c.get("hooks"):
                    labels = [f"[{h['style']}] {h['text']}" for h in c["hooks"]]
                    pick = st.radio("hook (on-screen text + cover)", range(len(labels)), index=c.get("hook_choice", 0),
                                    format_func=lambda i, l=labels: l[i], key=f"hk_{c['id']}")
                    choose_hook(c, pick + 1)
                if c.get("short"):
                    st.caption(f"short version: first {c['short']['duration']}s (same hook)")
                st.write(c["text"])
                st.caption(f"why: {c['reason']}")
            if use:
                keep.append(c)
    t = read_json(work / "transcript.json")
    if t.get("uncertain"):
        st.subheader(f"Uncertain words ({len(t['uncertain'])})")
        st.caption("Fix spelling here; captions are burned from these words.")
        for i in t["uncertain"][:200]:
            w = t["words"][i]
            new = st.text_input(f"{human_s(w['start'])} (p={w.get('p')})", w["w"], key=f"w_{i}")
            if new != w["w"]:
                w["w"], w["p"] = new, 1.0
    if st.button("Approve clips", type="primary"):
        data["clips"] = keep
        write_json(work / "clips.json", data)
        t["uncertain"] = [i for i in t.get("uncertain", []) if t["words"][i].get("p", 1) < 1.0]
        write_json(work / "transcript.json", t)
        approve(work, "clips", ReviewClips.files)
        st.success("Approved. The terminal continues; you can close this tab.")

else:
    st.subheader("Sound-off test: first 3 seconds, muted")
    manifest = (read_json(work / "shorts/manifest.json", {}) or {}).get("shorts", [])
    cols = st.columns(4)
    for n, m in enumerate(manifest):
        with cols[n % 4]:
            chk = m.get("muted_check", {})
            st.video(str(work / m["preview"]))
            (st.success if chk.get("ok") else st.error)(f"{m['id']}: {chk.get('problem') or 'readable without sound'}")
    data = read_json(work / "copy.json")
    st.caption("Edit any field. Captions are rebuilt from these fields when packaging. "
               "Red notes = grounding / policy problems to fix.")
    blocks = [("long", data["long"])] + list(data["clips"].items())
    for label, block in blocks:
        st.header("Long video" if label == "long" else label)
        kind = "long" if label == "long" else "short"
        cols = st.columns(max(1, min(3, len(block["platforms"]))))
        for n, (plat, copy) in enumerate(block["platforms"].items()):
            with cols[n % len(cols)]:
                st.subheader(get_platform(plat).label)
                for p in block.get("grounding", {}).get(plat, []):
                    st.error(p)
                for field, value in list(copy.items()):
                    if field == "spans":
                        st.caption(f"transcript sentences: {value}")
                        continue
                    k = f"{label}_{plat}_{field}"
                    if isinstance(value, list):
                        copy[field] = [x.strip() for x in st.text_area(field, "\n".join(value), key=k).splitlines()
                                       if x.strip()]
                    else:
                        copy[field] = st.text_area(field, value, key=k, height=140 if len(value) > 80 else 70)
                block["captions"][plat] = get_platform(plat).caption(kind, copy, {})
    if st.button("Approve all copy", type="primary"):
        write_json(work / "copy.json", data)
        approve(work, "copy", ReviewCopy.files)
        st.success("Approved. The terminal continues; you can close this tab.")
    with st.expander("raw JSON"):
        st.code(json.dumps(data, indent=2, ensure_ascii=False)[:20000], language="json")
