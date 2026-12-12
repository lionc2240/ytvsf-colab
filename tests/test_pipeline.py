"""Tests for pipeline helpers, Job and flows (no cv2/google/gradio needed). Run: python tests/test_pipeline.py"""
import os
import stat
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config as C
import pipeline


def wait_done(job, timeout=5):
    t = time.time()
    while job.running and time.time() - t < timeout:
        time.sleep(0.01)
    assert not job.running, "job did not finish"


# ── pure helpers ──────────────────────────────────────────────────────────────
def test_is_youtube_url():
    ok = ["https://www.youtube.com/watch?v=abc123", "http://youtu.be/abc123", "https://m.youtube.com/watch?v=x",
          "https://music.youtube.com/watch?v=x", " https://youtu.be/abc "]
    bad = ["", None, "hello", "https://vimeo.com/123", "https://youtube.com", "ftp://youtu.be/x",
           "https://evil.com/?u=https://youtu.be/x"]
    assert all(pipeline.is_youtube_url(u) for u in ok)
    assert not any(pipeline.is_youtube_url(u) for u in bad)


def test_sanitize_name():
    assert pipeline.sanitize_name("a/b⧸c\\d.mp4") == "a-b-c-d.mp4"
    assert pipeline.sanitize_name("plain.mp4") == "plain.mp4"


def test_append_log_collapses_progress():
    lines = []
    for l in ["start", "[download]  10.0% of 5MiB", "[download]  50.0% of 5MiB", "⏳ OCR Progress: 1/9",
              "⏳ OCR Progress: 2/9", "[VSF] scan 10%", "[VSF] scan 20%", "done"]:
        pipeline.append_log(lines, l)
    assert lines == ["start", "[VSF] scan 20%", "done"], lines
    capped = []
    for i in range(500):
        pipeline.append_log(capped, f"line {i}")
    assert len(capped) == 300 and capped[-1] == "line 499"


def test_line_writer_splits_lines_and_carriage_returns():
    out = []
    w = pipeline.LineWriter(out.append)
    w.write("hello\nwor")
    w.write("ld\r⏳ 1/3\r⏳ 2/3\n\n")
    w.write("tail-no-newline")
    w.flush()
    assert out == ["hello", "world", "⏳ 1/3", "⏳ 2/3", "tail-no-newline"], out


def test_format_elapsed_and_count_images(tmp):
    assert pipeline.format_elapsed(65) == "01:05" and pipeline.format_elapsed(3725) == "1:02:05"
    assert pipeline.format_elapsed(-5) == "00:00"
    d = os.path.join(tmp, "rgb"); os.makedirs(d)
    for n in ["a.jpeg", "b.PNG", "c.txt"]:
        open(os.path.join(d, n), "w").close()
    assert pipeline.count_images(d) == 2 and pipeline.count_images(None) == 0 and pipeline.count_images("/nope") == 0


def test_list_videos_newest_first(tmp):
    d = os.path.join(tmp, "vids"); os.makedirs(d)
    for i, n in enumerate(["old.mp4", "new.mkv", "note.txt", "mid.webm"]):
        p = os.path.join(d, n); open(p, "w").close(); os.utime(p, (1000 + i * 10,) * 2)
    os.utime(os.path.join(d, "old.mp4"), (500, 500))
    assert [n for n, _ in pipeline.list_videos(d)] == ["mid.webm", "new.mkv", "old.mp4"]
    assert pipeline.list_videos(os.path.join(tmp, "missing")) == []


def test_validate_and_box():
    good = {"top": 0.3, "bottom": 0.05, "left": 0.1, "right": 0.9}
    assert pipeline.validate_vsf(good) is good
    for bad in [{"top": 0.1, "bottom": 0.3, "left": 0, "right": 1}, {"top": 0.3, "bottom": 0, "left": 0.5, "right": 0.5},
                {"top": 1.2, "bottom": 0, "left": 0, "right": 1}]:
        try:
            pipeline.validate_vsf(bad)
            raise AssertionError(f"should reject {bad}")
        except ValueError:
            pass
    # top=0.3 from the bottom of a 1000px-high frame -> y1=700 ; bottom=0.05 -> y2=950
    assert pipeline.vsf_to_box(good, 2000, 1000) == (200, 700, 1800, 950)


# ── downloads (fake yt-dlp) ───────────────────────────────────────────────────
def _fake_ytdlp(bin_dir, out_dir, exit_code=0, title="my/video"):
    real = os.path.join(out_dir, title.replace("/", "⧸") + ".mp4")
    script = f"""#!{sys.executable}
import sys
print("[youtube] extracting")
print("[download]  50.0% of 5MiB")
if {exit_code} == 0:
    open({real!r}, "w").close()
    print({real!r})
sys.exit({exit_code})
"""
    p = os.path.join(bin_dir, "yt-dlp")
    with open(p, "w") as f:
        f.write(script)
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    return real


def _with_fake_ytdlp(tmp, name, **kw):
    bin_dir, out = os.path.join(tmp, "bin" + name), os.path.join(tmp, "out" + name)
    os.makedirs(bin_dir), os.makedirs(out)
    _fake_ytdlp(bin_dir, out, **kw)
    return bin_dir, out


def test_download_video_parses_path_and_sanitizes(tmp):
    bin_dir, out = _with_fake_ytdlp(tmp, "1")
    old = os.environ["PATH"]
    os.environ["PATH"] = bin_dir + os.pathsep + old
    try:
        logs, job = [], pipeline.Job()
        path = pipeline.download_video("https://youtu.be/x", out_dir=out, cookies=None, log=logs.append, job=job)
    finally:
        os.environ["PATH"] = old
    assert os.path.basename(path) == "my-video.mp4" and os.path.exists(path), path
    assert any("extracting" in l for l in logs) and any("không thấy file cookies" in l for l in logs)
    assert not any(l.endswith(".mp4") for l in logs) and job._proc is None


def test_download_video_failure_raises(tmp):
    bin_dir, out = _with_fake_ytdlp(tmp, "2", exit_code=1)
    old = os.environ["PATH"]
    os.environ["PATH"] = bin_dir + os.pathsep + old
    try:
        try:
            pipeline.download_video("https://youtu.be/x", out_dir=out, cookies=None, log=lambda m: None)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as e:
            assert "Tải video thất bại" in str(e)
    finally:
        os.environ["PATH"] = old


# ── Job ───────────────────────────────────────────────────────────────────────
def test_job_runs_in_background_and_captures_prints():
    C.state.stop_event.clear()
    job = pipeline.Job()
    gate = []

    def fn(j):
        print("hello from job")
        while not gate:
            time.sleep(0.01)
        print("second line")

    assert job.start(fn) is True
    assert job.running and job.start(fn) is False, "second start must be refused while running"
    gate.append(1)
    wait_done(job)
    snap = job.snapshot()
    assert snap["log"] == "hello from job\nsecond line" and snap["status"].startswith("Xong")
    assert job.start(lambda j: None) is True      # can start again after finishing
    wait_done(job)


def test_job_error_and_cancel():
    C.state.stop_event.clear()
    job = pipeline.Job()
    job.start(lambda j: (_ for _ in ()).throw(RuntimeError("boom")))
    wait_done(job)
    assert "LỖI: boom" in job.snapshot()["log"] and job.snapshot()["status"].startswith("Lỗi")

    def long_fn(j):
        while True:
            time.sleep(0.01)
            j.check()

    job.start(long_fn)
    assert job.cancel() is True
    wait_done(job)
    assert "Đã dừng theo yêu cầu" in job.snapshot()["log"] and job.snapshot()["status"].startswith("Đã dừng")
    assert job.cancel() is False, "nothing to cancel when idle"
    C.state.stop_event.clear()


def test_status_line_shows_time_images_and_ocr(tmp):
    job = pipeline.Job()
    d = os.path.join(tmp, "stat_rgb"); os.makedirs(d)
    for i in range(3):
        open(os.path.join(d, f"{i}.jpeg"), "w").close()
    job.running = True
    job.set_stage("Quét VideoSubFinder + OCR", rgb_dir=d)
    job.t0 = time.time() - 125
    C.state.total, C.state.done, C.state.scan_progress = 0, 0, 41.0
    line = job.status_line()
    assert line.startswith("Quét VideoSubFinder + OCR | 02:0") and "3 ảnh sub" in line and "quét 41%" in line, line
    C.state.total, C.state.done = 10, 4
    assert "OCR 4/10" in job.status_line()
    C.state.total = C.state.done = 0
    C.state.scan_progress = 0.0
    job.running = False
    assert "02:0" not in job.status_line(), "elapsed time only shown while running"


# ── flows with stubbed engines ────────────────────────────────────────────────
FRAME = types.SimpleNamespace(shape=(720, 1280, 3))


def _stub_modules(detected=True, make_srt=True):
    calls = {"headless": 0}
    ac = types.ModuleType("auto_crop")
    ac.detect_subtitle_region = lambda v: {"detected": detected, "confidence": 0.8, "box": (1, 2, 3, 4), "frame": FRAME,
                                           "vsf": {"top": 0.2, "bottom": 0.05, "left": 0.1, "right": 0.9}}
    ac.draw_preview = lambda r, p: (open(p, "w").write("x"), p)[1]
    ac.draw_box = lambda img, box, p: (calls.__setitem__("box", box), open(p, "w").write("x"), p)[2]
    ac.middle_frame = lambda v: FRAME
    hl = types.ModuleType("headless")

    def run_headless(video, top, bottom, left, right, output_dir=None, skip_if_exists=False):
        calls["headless"] += 1
        calls["args"] = (video, top, bottom, left, right, output_dir, skip_if_exists)
        if make_srt:
            open(os.path.splitext(video)[0] + ".srt", "w").write("1\n00:00:01,000 --> 00:00:02,000\nhi\n")
    hl.run_headless = run_headless
    sys.modules["auto_crop"], sys.modules["headless"] = ac, hl
    return calls


def _setup(tmp, name, token=True, download=True):
    t = os.path.join(tmp, name); os.makedirs(t)
    video = os.path.join(t, "vid.mp4")
    open(video, "w").write("v")
    pipeline.token_ready = lambda: token
    pipeline.VIDEO_DIR = t
    pipeline.DRIVE_SUB_DIR = os.path.join(t, "drive_subs")
    pipeline.PREVIEW_TEMPLATE = os.path.join(t, "prev_{}.jpg")
    pipeline._frame.update(video=None, img=None)
    downloads = []
    pipeline.download_video = lambda url, cookies=None, log=print, job=None, **k: (downloads.append(url), video)[1]
    return t, video, downloads


def _run(fn, *a, **k):
    C.state.stop_event.clear()
    job = pipeline.Job()
    job.start(lambda j: fn(j, *a, **k))
    wait_done(job)
    return job


def test_run_auto_full_flow(tmp):
    t, video, downloads = _setup(tmp, "auto")
    calls = _stub_modules()
    job = _run(pipeline.run_auto, "https://youtu.be/x")
    snap = job.snapshot()
    assert downloads == ["https://youtu.be/x"] and job.video == video
    assert calls["headless"] == 1, job.snapshot()["log"]
    assert calls["args"] == (video, 0.2, 0.05, 0.1, 0.9, os.path.join(t, "vid_out"), False), calls
    assert snap["srt"] and os.path.exists(snap["srt"]) and snap["srt"].startswith(os.path.join(t, "drive_subs"))
    assert snap["vsf"]["top"] == 0.2 and snap["vsf_seq"] == 1 and snap["preview"]
    assert pipeline._frame["video"] == video, "detection frame must be cached for slider previews"
    assert "Đã nhận diện vùng sub" in snap["log"] and snap["status"].startswith("Xong")


def test_run_auto_reuses_downloaded_video_without_download(tmp):
    t, video, downloads = _setup(tmp, "reuse")
    _stub_modules()
    job = _run(pipeline.run_auto, "", video=video)
    assert downloads == [] and "Dùng video đã tải" in job.snapshot()["log"] and job.snapshot()["srt"]


def test_run_auto_pause_after_detect_skips_extraction(tmp):
    t, video, _ = _setup(tmp, "pause")
    calls = _stub_modules()
    job = _run(pipeline.run_auto, "https://youtu.be/x", pause_after_detect=True)
    snap = job.snapshot()
    assert calls["headless"] == 0 and snap["srt"] is None and snap["vsf"] and "Đã dừng sau khi nhận diện" in snap["log"]


def test_run_auto_fallback_warns(tmp):
    _setup(tmp, "fb")
    _stub_modules(detected=False)
    job = _run(pipeline.run_auto, "https://youtu.be/x")
    assert "Không tìm thấy vùng sub rõ ràng" in job.snapshot()["log"]


def test_run_manual_uses_given_crop_and_skips_download_and_detection(tmp):
    t, video, downloads = _setup(tmp, "manual")
    calls = _stub_modules()
    sys.modules["auto_crop"].detect_subtitle_region = lambda v: (_ for _ in ()).throw(AssertionError("must not detect"))
    vsf = {"top": 0.3, "bottom": 0.0, "left": 0.0, "right": 1.0}
    job = _run(pipeline.run_manual, video, vsf)
    snap = job.snapshot()
    assert downloads == [] and calls["args"][1:5] == (0.3, 0.0, 0.0, 1.0)
    assert calls["box"] == (0, 504, 1280, 720), calls["box"]   # preview drawn from the chosen crop
    assert snap["vsf"] == vsf and snap["srt"]


def test_errors_are_reported_in_log(tmp):
    t, video, _ = _setup(tmp, "err")
    cases = [
        (lambda: _setup_token(tmp, "e1", True), pipeline.run_auto, ("not a link",), {}, "Link không hợp lệ"),
        (lambda: _setup_token(tmp, "e2", False), pipeline.run_auto, ("https://youtu.be/x",), {}, "Chưa xác thực Google"),
        (lambda: _setup_token(tmp, "e3", True), pipeline.run_auto, ("",), {"video": "/no/such.mp4"}, "Không thấy video đã chọn"),
        (lambda: _setup_token(tmp, "e4", True, make_srt=False), pipeline.run_auto, ("https://youtu.be/x",), {}, "Không tạo được file .srt"),
        (lambda: _setup_token(tmp, "e5", True), pipeline.run_manual, (None, {"top": .3, "bottom": 0, "left": 0, "right": 1}), {}, "Chưa có video"),
        (lambda: _setup_token(tmp, "e6", True), pipeline.run_manual, ("VIDEO", {"top": .1, "bottom": .3, "left": 0, "right": 1}), {}, "Vùng crop không hợp lệ"),
        (lambda: _setup_token(tmp, "e7", False), pipeline.run_manual, ("VIDEO", {"top": .3, "bottom": 0, "left": 0, "right": 1}), {}, "Chưa xác thực Google"),
    ]
    for setup, fn, args, kw, msg in cases:
        video = setup()
        args = tuple(video if a == "VIDEO" else a for a in args)
        job = _run(fn, *args, **kw)
        snap = job.snapshot()
        assert "LỖI" in snap["log"] and msg in snap["log"], (msg, snap["log"])
        assert snap["status"].startswith("Lỗi") and snap["srt"] is None


def _setup_token(tmp, name, token, make_srt=True):
    _, video, _ = _setup(tmp, name, token=token)
    _stub_modules(make_srt=make_srt)
    return video


if __name__ == "__main__":
    import inspect
    with tempfile.TemporaryDirectory() as tmp:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn(tmp) if inspect.signature(fn).parameters else fn()
                print("PASS", name)
