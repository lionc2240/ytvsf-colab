"""Tests for agy_crop (fake agy binary, fake auto_crop) and the AI step in pipeline.run_auto.
Run: python tests/test_agy_crop.py"""
import json
import os
import stat
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agy_crop
import config as C
import pipeline

FRAME = types.SimpleNamespace(shape=(720, 1280, 3))
drawn = []
fake_ac = types.ModuleType("auto_crop")
fake_ac.draw_box = lambda img, box, p: (drawn.append((box, p)), open(p, "w").write("img"), p)[2]
fake_ac.draw_preview = lambda r, p: (open(p, "w").write("x"), p)[1]
fake_ac.middle_frame = lambda v: FRAME


def install_fake_agy(bin_dir, stdout="", code=0, sleep=0, record=None):
    """A fake agy that records argv/cwd/images, then prints `stdout` and exits with `code`."""
    os.makedirs(bin_dir, exist_ok=True)
    script = f"""#!{sys.executable}
import json, os, sys, time
if {record!r}:
    json.dump({{"argv": sys.argv[1:], "files": sorted(os.listdir("."))}}, open({record!r}, "w"))
time.sleep({sleep})
sys.stdout.write({stdout!r})
sys.stderr.write("some diagnostics\\nfinal error line\\n")
sys.exit({code})
"""
    p = os.path.join(bin_dir, "agy")
    with open(p, "w") as f:
        f.write(script)
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)


class FakeAgy:
    def __init__(self, tmp, name, **kw):
        self.bin = os.path.join(tmp, name)
        self.record = os.path.join(tmp, name + ".json")
        install_fake_agy(self.bin, record=self.record, **kw)

    def __enter__(self):
        self.old = os.environ["PATH"]
        os.environ["PATH"] = self.bin + os.pathsep + self.old
        sys.modules["auto_crop"] = fake_ac
        return self

    def __exit__(self, *a):
        os.environ["PATH"] = self.old

    def calls(self):
        return json.load(open(self.record))


def reply(ok, x1, y1, x2, y2, extra=""):
    return extra + json.dumps({"ok": ok, "box": {"x1": x1, "y1": y1, "x2": x2, "y2": y2}}) + extra


# ── pure helpers ──────────────────────────────────────────────────────────────
def test_coordinate_conversions():
    assert agy_crop.box_to_norm((128, 576, 1152, 720), 1280, 720) == {"x1": 100, "y1": 800, "x2": 900, "y2": 1000}
    v = agy_crop.norm_to_vsf({"x1": 100, "y1": 800, "x2": 900, "y2": 1000})
    assert abs(v["top"] - 0.2) < 1e-9 and v["bottom"] == 0 and v["left"] == 0.1 and v["right"] == 0.9
    pipeline.validate_vsf(v)            # agy output must be accepted by the extractor


def test_parse_reply_accepts_json_inside_text():
    r = agy_crop.parse_reply("Sure! Here it is:\n```json\n" + reply(False, 50, 780, 950, 960) + "\n```")
    assert r == {"ok": False, "box": {"x1": 50, "y1": 780, "x2": 950, "y2": 960}}
    assert agy_crop.parse_reply(reply(True, 50.4, 780, 950, 960))["box"]["x1"] == 50


def test_parse_reply_rejects_bad_answers():
    bad = ["", "no json here", "{not json}", '{"ok": true}', '{"box": {"x1":1,"y1":1,"x2":2,"y2":2}}',
           reply("yes", 50, 780, 950, 960), reply(True, "a", 780, 950, 960), reply(True, True, 780, 950, 960),
           reply(True, 950, 780, 50, 960),        # x1 > x2
           reply(True, 50, 960, 950, 780),        # y1 > y2
           reply(True, 50, 780, 950, 1200),       # out of range
           reply(True, 50, 900, 950, 905),        # too thin (0.5%)
           reply(True, 400, 780, 500, 960),       # too narrow (10%)
           reply(True, 0, 0, 1000, 1000)]         # whole frame
    for text in bad:
        try:
            agy_crop.parse_reply(text)
            raise AssertionError(f"should reject: {text!r}")
        except ValueError:
            pass


# ── refine() with a fake agy ──────────────────────────────────────────────────
def test_refine_sends_frames_and_parses_reply(tmp):
    drawn.clear()
    with FakeAgy(tmp, "a1", stdout=reply(False, 50, 780, 950, 960)) as fake:
        res = agy_crop.refine([FRAME, FRAME, FRAME], (128, 576, 1152, 720))
        call = fake.calls()
    assert res["ok"] is False and abs(res["vsf"]["top"] - 0.22) < 1e-9 and abs(res["vsf"]["bottom"] - 0.04) < 1e-9
    assert call["files"] == ["check_1.jpg", "check_2.jpg", "check_3.jpg"], call
    assert call["argv"][0] == "-p" and "--dangerously-skip-permissions" in call["argv"]
    assert '"x1": 100, "y1": 800, "x2": 900, "y2": 1000' in call["argv"][1], "current box must be in the prompt"
    assert [b for b, _ in drawn] == [(128, 576, 1152, 720)] * 3
    assert not any(os.path.exists(p) for _, p in drawn), "temp images must be cleaned up"


def test_refine_failures_raise(tmp):
    for name, kw, msg in [("f1", {"code": 3}, "final error line"),
                          ("f2", {"stdout": "I think it looks fine"}, "không trả về JSON"),
                          ("f3", {"stdout": reply(True, 0, 0, 1000, 1000)}, "không hợp lý")]:
        with FakeAgy(tmp, name, **kw):
            try:
                agy_crop.refine([FRAME], (0, 500, 1280, 720))
                raise AssertionError(f"expected failure for {name}")
            except (RuntimeError, ValueError) as e:
                assert msg in str(e), (name, str(e))


def test_refine_timeout_kills_agy(tmp):
    with FakeAgy(tmp, "t1", sleep=30, stdout=reply(True, 50, 780, 950, 960)):
        t = time.time()
        try:
            agy_crop.refine([FRAME], (0, 500, 1280, 720), timeout=-29)   # communicate timeout = 1s
            raise AssertionError("expected timeout")
        except RuntimeError as e:
            assert "không phản hồi" in str(e)
        assert time.time() - t < 10


def test_refine_reports_process_for_cancel(tmp):
    seen = []
    with FakeAgy(tmp, "p1", stdout=reply(True, 50, 780, 950, 960)):
        agy_crop.refine([FRAME], (0, 500, 1280, 720), on_proc=seen.append)
    assert len(seen) == 2 and seen[0] is not None and seen[1] is None


# ── AI step inside pipeline.run_auto ──────────────────────────────────────────
AUTO_VSF = {"top": 0.2, "bottom": 0.0, "left": 0.1, "right": 0.9}


def setup_pipeline(tmp, name, detected=True, confidence=0.8):
    t = os.path.join(tmp, name); os.makedirs(t)
    video = os.path.join(t, "vid.mp4"); open(video, "w").write("v")
    pipeline.token_ready = lambda: True
    pipeline.VIDEO_DIR, pipeline.DRIVE_SUB_DIR = t, os.path.join(t, "subs")
    pipeline.PREVIEW_TEMPLATE = os.path.join(t, "prev_{}.jpg")
    pipeline._frame.update(video=None, img=None)
    calls = {}
    fake_ac.detect_subtitle_region = lambda v: {"detected": detected, "confidence": confidence,
                                                "box": (128, 576, 1152, 720), "vsf": dict(AUTO_VSF),
                                                "frame": FRAME, "sub_frames": [FRAME, FRAME]}
    hl = types.ModuleType("headless")

    def run_headless(video, top, bottom, left, right, **k):
        calls["crop"] = (top, bottom, left, right)
        open(os.path.splitext(video)[0] + ".srt", "w").write("1\n")
    hl.run_headless = run_headless
    sys.modules["headless"] = hl
    return video, calls


def run_job(*a, **k):
    C.state.stop_event.clear()
    job = pipeline.Job()
    job.start(lambda j: pipeline.run_auto(j, *a, **k))
    t = time.time()
    while job.running and time.time() - t < 10:
        time.sleep(0.01)
    return job


def test_ai_not_called_when_confident_and_not_asked(tmp):
    video, calls = setup_pipeline(tmp, "pa")
    with FakeAgy(tmp, "na", code=9) as fake:      # would fail loudly if called
        job = run_job("", video=video)
        assert not os.path.exists(fake.record)
    assert calls["crop"] == tuple(AUTO_VSF[k] for k in ("top", "bottom", "left", "right"))
    assert "AI" not in job.snapshot()["log"]


def test_ai_correction_is_used_when_asked(tmp):
    video, calls = setup_pipeline(tmp, "pb")
    with FakeAgy(tmp, "nb", stdout=reply(False, 50, 780, 950, 960)):
        job = run_job("", video=video, ai_check=True)
    snap = job.snapshot()
    assert abs(calls["crop"][0] - 0.22) < 1e-9 and abs(calls["crop"][1] - 0.04) < 1e-9, calls
    assert "AI đề xuất vùng crop khác" in snap["log"] and snap["vsf_seq"] == 2, "preview/sliders updated to AI crop"
    assert snap["status"].startswith("Xong")


def test_ai_auto_triggers_on_low_confidence_and_confirmation_keeps_crop(tmp):
    video, calls = setup_pipeline(tmp, "pc", confidence=0.2)
    with FakeAgy(tmp, "nc", stdout=reply(True, 100, 800, 900, 1000)) as fake:
        job = run_job("", video=video)
        assert os.path.exists(fake.record)
    snap = job.snapshot()
    assert "độ tin cậy thấp 20%" in snap["log"] and "AI xác nhận" in snap["log"]
    assert calls["crop"] == tuple(AUTO_VSF[k] for k in ("top", "bottom", "left", "right")) and snap["vsf_seq"] == 1


def test_ai_failure_falls_back_to_auto_crop(tmp):
    video, calls = setup_pipeline(tmp, "pd", detected=False, confidence=0.05)
    with FakeAgy(tmp, "nd", code=1):
        job = run_job("", video=video)
    snap = job.snapshot()
    assert "không tìm thấy sub" in snap["log"] and "giữ vùng của auto_crop" in snap["log"]
    assert calls["crop"] == tuple(AUTO_VSF[k] for k in ("top", "bottom", "left", "right"))
    assert snap["status"].startswith("Xong"), "AI failure must not fail the job"


def test_ai_missing_binary_is_skipped(tmp):
    video, calls = setup_pipeline(tmp, "pe")
    old = os.environ["PATH"]
    os.environ["PATH"] = os.path.join(tmp, "empty-bin")
    try:
        job = run_job("", video=video, ai_check=True)
    finally:
        os.environ["PATH"] = old
    assert "Không tìm thấy agy" in job.snapshot()["log"] and job.snapshot()["status"].startswith("Xong")


def test_stop_during_ai_check_cancels_job(tmp):
    video, calls = setup_pipeline(tmp, "pf")
    with FakeAgy(tmp, "nf", sleep=20, stdout=reply(True, 50, 780, 950, 960)):
        C.state.stop_event.clear()
        job = pipeline.Job()
        job.start(lambda j: pipeline.run_auto(j, "", video=video, ai_check=True))
        t = time.time()
        while job._proc is None and time.time() - t < 5:
            time.sleep(0.01)
        assert job._proc is not None, "agy process must be exposed for cancel"
        job.cancel()
        while job.running and time.time() - t < 10:
            time.sleep(0.01)
    snap = job.snapshot()
    assert snap["status"].startswith("Đã dừng") and "crop" not in calls, snap["log"]
    assert "giữ vùng của auto_crop" not in snap["log"]
    C.state.stop_event.clear()


if __name__ == "__main__":
    import inspect
    with tempfile.TemporaryDirectory() as tmp:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn(tmp) if inspect.signature(fn).parameters else fn()
                print("PASS", name)
