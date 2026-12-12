"""Tests for pipeline helpers and flow (no cv2/google/gradio needed). Run: python tests/test_pipeline.py"""
import os
import queue
import stat
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pipeline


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
    # download line followed by an OCR line are both progress lines -> they collapse together
    assert lines == ["start", "⏳ OCR Progress: 2/9", "[VSF] scan 20%", "done"] or \
        lines == ["start", "[VSF] scan 20%", "done"], lines
    capped = []
    for i in range(500):
        pipeline.append_log(capped, f"line {i}")
    assert len(capped) == 300 and capped[-1] == "line 499"


def test_queue_writer_splits_lines_and_carriage_returns():
    q = queue.Queue()
    w = pipeline.QueueWriter(q)
    w.write("hello\nwor")
    w.write("ld\r⏳ 1/3\r⏳ 2/3\n\n")
    w.write("tail-no-newline")
    w.flush()
    out = []
    while not q.empty():
        out.append(q.get()[1])
    assert out == ["hello", "world", "⏳ 1/3", "⏳ 2/3", "tail-no-newline"], out


def _fake_ytdlp(bin_dir, out_dir, exit_code=0, title="my/video"):
    """Create a fake yt-dlp that logs progress and prints the final path (with a slash-like char)."""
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


def test_download_video_parses_path_and_sanitizes(tmp):
    bin_dir, out = os.path.join(tmp, "bin1"), os.path.join(tmp, "out1")
    os.makedirs(bin_dir), os.makedirs(out)
    _fake_ytdlp(bin_dir, out)
    old = os.environ["PATH"]
    os.environ["PATH"] = bin_dir + os.pathsep + old
    try:
        logs = []
        path = pipeline.download_video("https://youtu.be/x", out_dir=out, cookies=None, log=logs.append)
    finally:
        os.environ["PATH"] = old
    assert os.path.basename(path) == "my-video.mp4" and os.path.exists(path), path
    assert any("extracting" in l for l in logs) and any("không thấy file cookies" in l for l in logs)
    assert not any(l.endswith(".mp4") for l in logs), "final path must not be logged as a normal line"


def test_download_video_failure_raises(tmp):
    bin_dir, out = os.path.join(tmp, "bin2"), os.path.join(tmp, "out2")
    os.makedirs(bin_dir), os.makedirs(out)
    _fake_ytdlp(bin_dir, out, exit_code=1)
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


def _stub_modules(srt_text="1\n00:00:01,000 --> 00:00:02,000\nhi\n", detected=True, make_srt=True):
    calls = {}
    ac = types.ModuleType("auto_crop")
    ac.detect_subtitle_region = lambda v: {"detected": detected, "confidence": 0.8, "box": (1, 2, 3, 4),
                                           "vsf": {"top": 0.2, "bottom": 0.05, "left": 0.1, "right": 0.9}}
    ac.draw_preview = lambda r, p: (open(p, "w").write("x"), p)[1]
    hl = types.ModuleType("headless")

    def run_headless(video, top, bottom, left, right, output_dir=None, skip_if_exists=False):
        calls["args"] = (video, top, bottom, left, right, output_dir, skip_if_exists)
        if make_srt:
            open(os.path.splitext(video)[0] + ".srt", "w").write(srt_text)
    hl.run_headless = run_headless
    sys.modules["auto_crop"], sys.modules["headless"] = ac, hl
    return calls


def _patch(tmp, token=True):
    video = os.path.join(tmp, "vid.mp4")
    open(video, "w").write("v")
    pipeline.token_ready = lambda: token
    pipeline.download_video = lambda url, cookies=None, log=print, **k: video
    pipeline.VIDEO_DIR = tmp
    pipeline.DRIVE_SUB_DIR = os.path.join(tmp, "drive_subs")
    pipeline.PREVIEW_PATH = os.path.join(tmp, "prev.jpg")
    return video


def test_run_auto_flow(tmp):
    t = os.path.join(tmp, "auto"); os.makedirs(t)
    video = _patch(t)
    calls = _stub_modules()
    previews, logs = [], []
    res = pipeline.run("https://youtu.be/x", None, log=logs.append, on_preview=previews.append)
    assert calls["args"] == (video, 0.2, 0.05, 0.1, 0.9, os.path.join(t, "vid_out"), False), calls
    assert os.path.exists(res["drive_srt"]) and res["drive_srt"].startswith(os.path.join(t, "drive_subs"))
    assert previews == [pipeline.PREVIEW_PATH] and res["preview"] == pipeline.PREVIEW_PATH
    assert any("Đã nhận diện vùng sub" in l for l in logs)


def test_run_fallback_warns_and_manual_skips_detection(tmp):
    t = os.path.join(tmp, "fb"); os.makedirs(t)
    _patch(t)
    _stub_modules(detected=False)
    logs = []
    pipeline.run("https://youtu.be/x", None, log=logs.append)
    assert any("Không tìm thấy vùng sub rõ ràng" in l for l in logs)

    calls = _stub_modules()
    sys.modules["auto_crop"].detect_subtitle_region = lambda v: (_ for _ in ()).throw(AssertionError("must not run"))
    res = pipeline.run("https://youtu.be/x", {"top": 0.3, "bottom": 0.0, "left": 0.0, "right": 1.0}, log=lambda m: None)
    assert calls["args"][1:5] == (0.3, 0.0, 0.0, 1.0) and res["preview"] is None


def test_run_errors(tmp):
    t = os.path.join(tmp, "err"); os.makedirs(t)
    _patch(t)
    for url, token, make_srt, msg in [("not a link", True, True, "Link không hợp lệ"),
                                      ("https://youtu.be/x", False, True, "Chưa xác thực Google"),
                                      ("https://youtu.be/x", True, False, "Không tạo được file .srt")]:
        _patch(t, token=token)
        _stub_modules(make_srt=make_srt)
        try:
            pipeline.run(url, None, log=lambda m: None)
            raise AssertionError(f"expected error for {url}")
        except (ValueError, RuntimeError) as e:
            assert msg in str(e), (msg, str(e))


if __name__ == "__main__":
    import inspect
    with tempfile.TemporaryDirectory() as tmp:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn(tmp) if inspect.signature(fn).parameters else fn()
                print("PASS", name)
