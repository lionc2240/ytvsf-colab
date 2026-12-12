"""Tests for app.py watcher logic with a fake gradio module. Run: python tests/test_app_logic.py"""
import os
import sys
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fake_gr = mock.MagicMock()
fake_gr.update = lambda **kw: dict(kw) or {"noop": True}
sys.modules["gradio"] = fake_gr
import app  # noqa: E402
import pipeline  # noqa: E402

VSF = {"top": 0.3333, "bottom": 0.05, "left": 0.1, "right": 0.9}
SLIDERS = slice(4, 8)   # outputs: log, status, preview, srt, top, bottom, left, right, videos


def fresh_job():
    app.job = pipeline.Job()
    app.pipeline.list_videos = lambda d=None: [("v.mp4", "/x/v.mp4")]
    return app.job


def drain(gen, limit=50):
    out = []
    for item in gen:
        out.append(item)
        assert len(out) < limit
    return out


def test_idle_watch_syncs_existing_crop_once_and_refreshes_videos():
    job = fresh_job()
    job.set_vsf(VSF, "/tmp/p.jpg")          # e.g. page reloaded after an earlier detection
    out = drain(app._watch())
    assert len(out) == 2
    assert out[0][SLIDERS] == tuple({"value": round(VSF[k], 3)} for k in app.SLIDER_KEYS)
    assert out[0][2] == "/tmp/p.jpg" and out[0][1] == "Sẵn sàng"
    assert out[0][8] == {"noop": True} and out[1][8] == {"choices": [("v.mp4", "/x/v.mp4")]}


def test_running_watch_streams_and_does_not_override_user_sliders():
    job = fresh_job()
    gate = []

    def fn(j):
        print("working")
        j.set_vsf(VSF, "/tmp/p1.jpg")
        while not gate:
            time.sleep(0.01)

    job.start(fn)
    time.sleep(0.2)
    gen = app._watch()
    first = next(gen)
    assert "working" in first[0] and first[SLIDERS][0] == {"value": round(VSF["top"], 3)}
    second = next(gen)                       # same crop seq -> sliders must be left alone
    assert second[SLIDERS] == ({"noop": True},) * 4
    gate.append(1)
    rest = drain(gen)
    assert rest[-1][8].get("choices"), "dropdown refreshed when the job ends"
    assert rest[-1][1].startswith("Xong")


def test_start_auto_attaches_when_job_already_running():
    job = fresh_job()
    gate = []
    job.start(lambda j: [time.sleep(0.01) for _ in iter(lambda: bool(gate), True)])
    gen = app._start_auto("https://youtu.be/x", None, False)
    first = next(gen)
    assert "Đang có tác vụ chạy" in first[0]
    gate.append(1)
    drain(gen)


def test_stop_cancels_running_job():
    job = fresh_job()

    def fn(j):
        while True:
            time.sleep(0.01)
            j.check()

    job.start(fn)
    app._stop()
    t = time.time()
    while job.running and time.time() - t < 5:
        time.sleep(0.01)
    assert not job.running and job.snapshot()["status"].startswith("Đã dừng")
    pipeline.C.state.stop_event.clear()


def test_manual_start_passes_sliders_and_falls_back_to_last_video():
    job = fresh_job()
    seen = {}
    pipeline.run_manual = lambda j, video, vsf: seen.update(video=video, vsf=vsf)
    job.video = "/x/last.mp4"
    drain(app._start_manual(None, 0.4, 0.1, 0.0, 1.0))
    assert seen == {"video": "/x/last.mp4", "vsf": {"top": 0.4, "bottom": 0.1, "left": 0.0, "right": 1.0}}
    drain(app._start_manual("/x/picked.mp4", 0.4, 0.1, 0.0, 1.0))
    assert seen["video"] == "/x/picked.mp4"


def test_slider_preview_handles_missing_video_and_bad_box():
    job = fresh_job()
    assert app._slider_preview(None, 0.3, 0, 0, 1) == {"noop": True}
    pipeline.preview_for = lambda v, vsf: (_ for _ in ()).throw(ValueError("bad"))
    assert app._slider_preview("/x/v.mp4", 0.1, 0.3, 0, 1) == {"noop": True}
    pipeline.preview_for = lambda v, vsf: "/tmp/new.jpg"
    assert app._slider_preview("/x/v.mp4", 0.3, 0, 0, 1) == "/tmp/new.jpg"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
