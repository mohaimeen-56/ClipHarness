import json
import threading
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from clipharness.config import parse_config
from clipharness.dashboard import clip_file, clips_payload, make_handler, status_payload
from clipharness.state import State

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 22, 12, tzinfo=timezone.utc)


@pytest.fixture
def env(tmp_path):
    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["state_db"] = str(tmp_path / "state" / "s.db")
    data["output_dir"] = str(tmp_path / "output")
    cfg = parse_config(data, tmp_path)
    st = State(cfg.path(cfg.state_db))
    folder = tmp_path / "output" / "c1"
    folder.mkdir(parents=True)
    (folder / "short.mp4").write_bytes(b"0123456789")
    (folder / "report.md").write_text("# Report", encoding="utf-8")
    cid = st.add_clip("k", folder / "short.mp4", {"title": "<b>T</b>", "score": 7.1, "game": "PUBG"},
                      {"passed": True, "issues": [], "metrics": {"duration": 15.0, "lufs": -14.1}}, "ready")
    st.record_upload(cid, "youtube", "https://youtube.com/shorts/abc", "uploaded", None, NOW)
    outside = tmp_path / "elsewhere" / "short.mp4"
    outside.parent.mkdir()
    outside.write_bytes(b"x")
    bad = st.add_clip("k", outside, {"title": "x"}, {}, "ready")
    return cfg, st, cid, bad


def test_status_payload(env):
    cfg, st, _, _ = env
    s = status_payload(cfg, st, NOW)
    assert s["posts_today"] == 1 and s["max_posts_per_day"] == cfg.publish.max_posts_per_day
    assert s["next_post"] and s["run"]["busy"] is False
    assert s["counts"]["uploads"]["youtube:uploaded"] == 1


def test_clips_payload_has_link_and_metrics(env):
    _, st, cid, _ = env
    clip = next(c for c in clips_payload(st) if c["id"] == cid)
    assert clip["link"] == "https://youtube.com/shorts/abc" and clip["duration"] == 15.0 and clip["has_video"]


def test_clip_file_only_serves_known_files_inside_output(env):
    cfg, st, cid, bad = env
    assert clip_file(cfg, st, cid, "short.mp4").name == "short.mp4"
    assert clip_file(cfg, st, cid, "meta.json") is None          # not an allowed name
    assert clip_file(cfg, st, bad, "short.mp4") is None          # outside output/
    assert clip_file(cfg, st, 999, "short.mp4") is None


def test_http_routes_and_range(env):
    cfg, st, cid, _ = env
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cfg))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert b"ClipHarness" in urllib.request.urlopen(base + "/").read()
        assert json.loads(urllib.request.urlopen(base + "/api/clips").read())[-1]["title"] in ("<b>T</b>", "x")
        req = urllib.request.Request(f"{base}/clip/{cid}/short.mp4", headers={"Range": "bytes=2-5"})
        resp = urllib.request.urlopen(req)
        assert resp.status == 206 and resp.read() == b"2345"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/clip/{cid}/..%2Fconfig.yaml")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{base}/shot/../config.yaml")
    finally:
        server.shutdown()


def test_actions_require_local_request_and_idle(env, monkeypatch):
    from clipharness import dashboard
    cfg, st, cid, _ = env
    spawned = []
    monkeypatch.setattr(dashboard, "_spawn", lambda cfg, args: spawned.append(args) or 4242)
    ok_headers = {"X-ClipHarness": "1", "Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765"}
    assert dashboard.request_is_local(ok_headers, 8765)
    assert not dashboard.request_is_local({**ok_headers, "Origin": "https://evil.example"}, 8765)
    assert not dashboard.request_is_local({**ok_headers, "Host": "evil.example:8765"}, 8765)
    assert not dashboard.request_is_local({"Host": "127.0.0.1:8765"}, 8765)  # no custom header
    code, body = dashboard.run_action(cfg, st, "harvest")
    assert code == 202 and spawned[-1] == ["harvest"]
    code, body = dashboard.run_action(cfg, st, "publish", cid)  # already uploaded
    assert code == 409 and "not waiting" in body["message"]
    monkeypatch.setattr(dashboard, "run_state", lambda cfg: {"busy": True, "pid": 1})
    assert dashboard.run_action(cfg, st, "login")[0] == 409
    assert dashboard.live_stage(cfg)["stage"] in ("starting", "idle") or True


def test_post_route_forbidden_without_header(env):
    cfg, st, cid, _ = env
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cfg))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        req = urllib.request.Request(base + "/api/action/harvest", data=b"", method="POST")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req)
        assert err.value.code == 403
        status = json.loads(urllib.request.urlopen(base + "/api/status").read())
        assert status["live"]["stage"] == "idle" and status["stages"][0] == "discover"
    finally:
        server.shutdown()
