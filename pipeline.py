"""pipeline.py — YouTube link -> auto crop -> VideoSubFinder + OCR -> SRT (driven by app.py).

Heavy / Colab-only imports (cv2, google auth, headless) are done lazily so the pure
helpers in this file can be imported and tested anywhere.

The work runs in a background `Job` that lives on the server, so the UI can reconnect
(page reload) and keep watching it, stop it, and re-run it with a hand-tuned crop.
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import config as C

VIDEO_DIR = "/content"
DRIVE_SUB_DIR = "/content/drive/MyDrive/AutoVSF/Subtitles"
COOKIES_PATH = "/content/drive/MyDrive/www.youtube.com_cookies.txt"
PREVIEW_TEMPLATE = "/tmp/ytvsf_preview_{}.jpg"
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm"}
AI_CONF_THRESHOLD = 0.3     # below this auto_crop confidence, agy is asked to double-check automatically

_YT_RE = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/\S+$", re.I)
_BAD_NAME_CHARS = re.compile(r"[\\/⧸]")


class Cancelled(Exception):
    """Raised inside the pipeline when the user pressed Stop."""


def is_youtube_url(url):
    return bool(_YT_RE.match((url or "").strip()))


def sanitize_name(name):
    """Same rule as the old notebook cell: slashes in a file name become '-'."""
    return _BAD_NAME_CHARS.sub("-", name)


def list_videos(directory=None):
    """Downloaded videos as [(file name, full path)], newest first."""
    directory = directory or VIDEO_DIR
    if not os.path.isdir(directory):
        return []
    found = [os.path.join(directory, f) for f in os.listdir(directory)
             if Path(f).suffix.lower() in VIDEO_EXTS]
    found.sort(key=os.path.getmtime, reverse=True)
    return [(os.path.basename(p), p) for p in found]


# ── Crop geometry ─────────────────────────────────────────────────────────────
def validate_vsf(vsf):
    """vsf = dict(top, bottom, left, right) in VideoSubFinder convention (from the bottom edge)."""
    if not (0 <= vsf["bottom"] < vsf["top"] <= 1 and 0 <= vsf["left"] < vsf["right"] <= 1):
        raise ValueError("Vùng crop không hợp lệ: cần Top > Bottom và Right > Left (giá trị 0..1).")
    return vsf


def vsf_to_box(vsf, width, height):
    """VideoSubFinder fractions -> (x1, y1, x2, y2) pixels."""
    return (round(vsf["left"] * width), round((1 - vsf["top"]) * height),
            round(vsf["right"] * width), round((1 - vsf["bottom"]) * height))


_frame = {"video": None, "img": None}
_preview_seq = [0]


def _next_preview_path():
    _preview_seq[0] += 1
    old = PREVIEW_TEMPLATE.format(_preview_seq[0] - 2)
    if os.path.exists(old):
        os.remove(old)
    return PREVIEW_TEMPLATE.format(_preview_seq[0])


def preview_for(video, vsf):
    """Preview image of `video` with the crop box drawn. Reuses the cached frame per video."""
    import auto_crop
    if _frame["video"] != video:
        _frame.update(video=video, img=auto_crop.middle_frame(video))
    h, w = _frame["img"].shape[:2]
    return auto_crop.draw_box(_frame["img"], vsf_to_box(validate_vsf(vsf), w, h), _next_preview_path())


# ── Log helpers (used to stream stdout into the Gradio textbox) ───────────────
def _is_progress(line):
    return (line.startswith("⏳") or ("[VSF]" in line and "%" in line)
            or (line.startswith("[download]") and "%" in line))


def append_log(lines, line, max_lines=300):
    """Append a log line; consecutive progress lines replace each other instead of flooding."""
    if lines and _is_progress(line) and _is_progress(lines[-1]):
        lines[-1] = line
    else:
        lines.append(line)
    del lines[:-max_lines]


class LineWriter(io.TextIOBase):
    """File-like object that calls on_line for every completed line (split on \\n and \\r)."""

    def __init__(self, on_line):
        self.on_line = on_line
        self._buf = ""

    def write(self, s):
        self._buf += s
        parts = re.split(r"[\r\n]", self._buf)
        self._buf = parts.pop()
        for p in parts:
            if p.strip():
                self.on_line(p.rstrip())
        return len(s)

    def flush(self):
        if self._buf.strip():
            self.on_line(self._buf.rstrip())
        self._buf = ""


def format_elapsed(seconds):
    m, s = divmod(max(0, int(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def count_images(rgb_dir):
    if not rgb_dir or not os.path.isdir(rgb_dir):
        return 0
    return sum(1 for f in os.listdir(rgb_dir) if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")))


# ── Background job ────────────────────────────────────────────────────────────
class Job:
    """One pipeline run in a background thread. Survives page reloads; the UI only watches it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._proc = None
        self.running = False
        self.cancelled = False
        self.lines = []
        self.stage = "Sẵn sàng"
        self.t0 = None
        self.rgb_dir = None
        self.preview = None
        self.srt = None
        self.vsf = None
        self.vsf_seq = 0
        self.video = None          # last video used; kept across runs so it can be re-run

    # -- called from the worker thread --
    def log(self, line):
        with self._lock:
            append_log(self.lines, line)

    def set_stage(self, stage, rgb_dir=None):
        with self._lock:
            self.stage, self.t0, self.rgb_dir = stage, time.time(), rgb_dir

    def set_vsf(self, vsf, preview):
        with self._lock:
            self.vsf, self.preview = vsf, preview
            self.vsf_seq += 1

    def check(self):
        if self.cancelled:
            raise Cancelled()

    # -- called from the UI --
    def start(self, fn):
        """Run fn(job) in the background. Returns False if a job is already running."""
        with self._lock:
            if self.running:
                return False
            self.running, self.cancelled = True, False
            self.lines, self.srt, self.stage, self.t0, self.rgb_dir = [], None, "Bắt đầu", time.time(), None
        self._thread = threading.Thread(target=self._target, args=(fn,), daemon=True)
        self._thread.start()
        return True

    def _target(self, fn):
        try:
            with contextlib.redirect_stdout(LineWriter(self.log)):
                fn(self)
            self.set_stage("Xong")
        except Cancelled:
            self.log("Đã dừng theo yêu cầu.")
            self.set_stage("Đã dừng")
        except Exception as e:
            self.log(f"LỖI: {e}")
            self.set_stage("Lỗi")
        finally:
            self.running = False

    def cancel(self):
        """Stop the current run: ask the engine to stop and kill external processes."""
        if not self.running:
            return False
        self.cancelled = True
        C.state.stop_event.set()
        if self._proc is not None:
            self._proc.terminate()
        try:
            subprocess.run(["pkill", "-f", "VideoSubFinderWXW"], capture_output=True)
        except FileNotFoundError:
            pass
        return True

    def status_line(self):
        with self._lock:
            stage, t0, rgb_dir, running = self.stage, self.t0, self.rgb_dir, self.running
        parts = [stage]
        if running and t0:
            parts.append(format_elapsed(time.time() - t0))
        if rgb_dir:
            parts.append(f"{count_images(rgb_dir)} ảnh sub")
            if running and C.state.total > 0:
                parts.append(f"OCR {C.state.done}/{C.state.total}")
            elif running and C.state.scan_progress:
                parts.append(f"quét {C.state.scan_progress:.0f}%")
        return " | ".join(parts)

    def snapshot(self):
        with self._lock:
            lines, preview, srt = list(self.lines), self.preview, self.srt
            vsf, seq, running = self.vsf, self.vsf_seq, self.running
        return {"log": "\n".join(lines), "status": self.status_line(), "preview": preview, "srt": srt,
                "vsf": vsf, "vsf_seq": seq, "running": running}


# ── Google OCR auth (one-time, replaces the input() prompt in ocr.get_credentials) ──
_flow = None


def token_ready():
    """True when token.json exists and is usable (valid, or refreshable)."""
    tok = C.token_file()
    if not os.path.exists(tok):
        return False
    try:
        from google.oauth2.credentials import Credentials
        creds = Credentials.from_authorized_user_file(tok, [C.SCOPES])
    except Exception:
        return False
    return bool(creds and (creds.valid or creds.refresh_token))


def auth_start():
    """Return the Google login URL. Raises FileNotFoundError if credentials.json is missing."""
    global _flow
    cred = C.credentials_file()
    if not os.path.exists(cred):
        raise FileNotFoundError(f"Không tìm thấy credentials.json tại: {cred}")
    from google_auth_oauthlib.flow import InstalledAppFlow
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    _flow = InstalledAppFlow.from_client_secrets_file(
        cred, scopes=[C.SCOPES], redirect_uri="http://localhost:8080/")
    url, _ = _flow.authorization_url(prompt="consent", access_type="offline")
    return url


def auth_finish(response_url):
    """Exchange the pasted localhost URL for a token and save it as token.json."""
    if _flow is None:
        raise RuntimeError("Hãy bấm 'Lấy link xác thực' trước.")
    response_url = (response_url or "").strip()
    if "github.dev" in response_url:
        response_url = response_url.replace(response_url.split("/?")[0], "http://localhost:8080")
    _flow.fetch_token(authorization_response=response_url)
    with open(C.token_file(), "w") as f:
        f.write(_flow.credentials.to_json())
    return f"Đã lưu token tại {C.token_file()}"


# ── Pipeline steps ────────────────────────────────────────────────────────────
def download_video(url, out_dir=VIDEO_DIR, cookies=COOKIES_PATH, log=print, job=None):
    """Download with yt-dlp (720p max, mp4). Returns the final video path."""
    cmd = ["yt-dlp", "--no-playlist", "--newline", "--remote-components", "ejs:github",
           "-f", "bestvideo[height<=720]+bestaudio/best", "--merge-output-format", "mp4",
           "--trim-filenames", "150", "-P", out_dir, "-o", "%(title)s.%(ext)s",
           "--print", "after_move:filepath", "--no-simulate"]
    if cookies and os.path.exists(cookies):
        cmd += ["--cookies", cookies]
    else:
        log(f"Cảnh báo: không thấy file cookies ({cookies}), YouTube có thể chặn tải.")
    cmd.append(url.strip())

    path = None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        if job is not None:
            job._proc = proc
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if os.path.isabs(line) and os.path.exists(line):
                path = line
            else:
                log(line)
    if job is not None:
        job._proc = None
        job.check()
    if proc.returncode != 0 or not path:
        raise RuntimeError("Tải video thất bại (kiểm tra link và file cookies).")

    clean = os.path.join(os.path.dirname(path), sanitize_name(os.path.basename(path)))
    if clean != path:
        os.rename(path, clean)
        path = clean
    return path


def _require_token():
    if not token_ready():
        raise RuntimeError("Chưa xác thực Google OCR. Mở mục 'Xác thực Google' bên dưới và làm một lần.")


def _extract(job, video, vsf):
    """Steps 3-4: VideoSubFinder + OCR, then save the SRT."""
    job.check()
    out_dir = os.path.join(VIDEO_DIR, f"{Path(video).stem}_out")
    job.set_stage("Quét VideoSubFinder + OCR", rgb_dir=os.path.join(out_dir, "RGBImages"))
    print("[3/4] Trích xuất sub (VideoSubFinder) + OCR...")
    import headless
    headless.run_headless(video, vsf["top"], vsf["bottom"], vsf["left"], vsf["right"],
                          output_dir=out_dir, skip_if_exists=False)
    job.check()

    print("[4/4] Lưu file SRT...")
    srt = str(Path(video).with_suffix(".srt"))
    if not os.path.exists(srt):
        raise RuntimeError("Không tạo được file .srt (xem log phía trên).")
    os.makedirs(DRIVE_SUB_DIR, exist_ok=True)
    drive_srt = os.path.join(DRIVE_SUB_DIR, os.path.basename(srt))
    shutil.copy(srt, drive_srt)
    with job._lock:
        job.srt = drive_srt
    print(f"Hoàn thành. SRT đã lưu lên Drive: {drive_srt}")


def _ai_refine(job, r, asked):
    """Ask agy to double-check the detected crop. Returns the vsf to use (auto_crop's on any failure)."""
    import agy_crop
    if not agy_crop.available():
        if asked:
            print("Không tìm thấy agy, bỏ qua bước AI kiểm tra (chạy cell cài agy ở Bước 3b).")
        return r["vsf"]
    why = "theo yêu cầu" if asked else ("không tìm thấy sub" if not r["detected"]
                                          else f"độ tin cậy thấp {r['confidence']:.0%}")
    print(f"[2b/4] Nhờ AI (agy) kiểm tra vùng crop ({why})...")
    job.set_stage("AI (agy) kiểm tra vùng crop")
    try:
        res = agy_crop.refine(r["sub_frames"], r["box"], on_proc=lambda p: setattr(job, "_proc", p))
    except Exception as e:
        job.check()                      # Stop pressed: raise Cancelled instead of reporting a failure
        print(f"AI không trả kết quả dùng được, giữ vùng của auto_crop: {e}")
        return r["vsf"]
    job.check()
    if res["ok"]:
        print("AI xác nhận vùng crop hợp lý.")
        return r["vsf"]
    print("AI đề xuất vùng crop khác, dùng vùng của AI.")
    return res["vsf"]


def run_auto(job, url, video=None, pause_after_detect=False, ai_check=False, cookies=COOKIES_PATH):
    """Link (or an already downloaded `video`) -> auto crop -> extract -> SRT."""
    if video:
        if not os.path.isfile(video):
            raise ValueError(f"Không thấy video đã chọn: {video}")
    elif not is_youtube_url(url):
        raise ValueError("Link không hợp lệ. Hãy dán link YouTube (youtube.com hoặc youtu.be), "
                         "hoặc chọn một video đã tải.")
    _require_token()

    if video:
        print(f"[1/4] Dùng video đã tải: {os.path.basename(video)}")
    else:
        job.set_stage("Tải video")
        print("[1/4] Tải video từ YouTube...")
        video = download_video(url, cookies=cookies, log=print, job=job)
        print(f"Đã tải: {os.path.basename(video)}")
    job.video = video
    job.check()

    job.set_stage("Nhận diện vùng sub")
    print("[2/4] Tự động nhận diện vùng phụ đề...")
    import auto_crop
    r = auto_crop.detect_subtitle_region(video)
    _frame.update(video=video, img=r["frame"])
    preview = auto_crop.draw_preview(r, _next_preview_path())
    job.set_vsf(r["vsf"], preview)
    if r["detected"]:
        print(f"Đã nhận diện vùng sub (độ tin cậy {r['confidence']:.0%}): box={r['box']}")
    else:
        print("Không tìm thấy vùng sub rõ ràng, dùng dải dưới cùng làm mặc định.")
    job.check()

    vsf = r["vsf"]
    if ai_check or not r["detected"] or r["confidence"] < AI_CONF_THRESHOLD:
        vsf = _ai_refine(job, r, ai_check)
        if vsf is not r["vsf"]:
            job.set_vsf(vsf, preview_for(video, vsf))
    job.check()

    if pause_after_detect:
        print("Đã dừng sau khi nhận diện. Chỉnh vùng crop nếu cần rồi bấm 'Chạy với vùng crop này'.")
        return
    _extract(job, video, vsf)


def run_manual(job, video, vsf):
    """Re-run on an already downloaded video with a hand-set crop (no download, no detection)."""
    if not video or not os.path.isfile(video):
        raise ValueError("Chưa có video: chạy tự động một lần hoặc chọn video đã tải.")
    validate_vsf(vsf)
    _require_token()
    job.video = video
    job.set_vsf(vsf, preview_for(video, vsf))
    print(f"[2/4] Dùng vùng crop thủ công cho: {os.path.basename(video)}")
    _extract(job, video, vsf)
