"""pipeline.py — YouTube link -> auto crop -> VideoSubFinder + OCR -> SRT (driven by app.py).

Heavy / Colab-only imports (cv2, google auth, headless) are done lazily so the pure
helpers in this file can be imported and tested anywhere.
"""
import io
import os
import re
import shutil
import subprocess
from pathlib import Path

import config as C

VIDEO_DIR = "/content"
DRIVE_SUB_DIR = "/content/drive/MyDrive/AutoVSF/Subtitles"
COOKIES_PATH = "/content/drive/MyDrive/www.youtube.com_cookies.txt"
PREVIEW_PATH = "/tmp/auto_crop_preview.jpg"

_YT_RE = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/\S+$", re.I)
_BAD_NAME_CHARS = re.compile(r"[\\/⧸]")


def is_youtube_url(url):
    return bool(_YT_RE.match((url or "").strip()))


def sanitize_name(name):
    """Same rule as the old notebook cell: slashes in a file name become '-'."""
    return _BAD_NAME_CHARS.sub("-", name)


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


class QueueWriter(io.TextIOBase):
    """File-like object that puts every completed line (split on \\n and \\r) into a queue."""

    def __init__(self, q):
        self.q = q
        self._buf = ""

    def write(self, s):
        self._buf += s
        parts = re.split(r"[\r\n]", self._buf)
        self._buf = parts.pop()
        for p in parts:
            if p.strip():
                self.q.put(("log", p.rstrip()))
        return len(s)

    def flush(self):
        if self._buf.strip():
            self.q.put(("log", self._buf.rstrip()))
        self._buf = ""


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
def download_video(url, out_dir=VIDEO_DIR, cookies=COOKIES_PATH, log=print):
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
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if os.path.isabs(line) and os.path.exists(line):
                path = line
            else:
                log(line)
    if proc.returncode != 0 or not path:
        raise RuntimeError("Tải video thất bại (kiểm tra link và file cookies).")

    clean = os.path.join(os.path.dirname(path), sanitize_name(os.path.basename(path)))
    if clean != path:
        os.rename(path, clean)
        path = clean
    return path


def run(url, manual_crop=None, log=print, on_preview=None, cookies=COOKIES_PATH):
    """Full pipeline. manual_crop: None for auto-detect, or dict(top, bottom, left, right).

    Returns dict(video, srt, drive_srt, preview).
    """
    if not is_youtube_url(url):
        raise ValueError("Link không hợp lệ. Hãy dán link YouTube (youtube.com hoặc youtu.be).")
    if not token_ready():
        raise RuntimeError("Chưa xác thực Google OCR. Mở mục 'Xác thực Google' bên dưới và làm một lần.")

    log("[1/4] Tải video từ YouTube...")
    video = download_video(url, cookies=cookies, log=log)
    log(f"Đã tải: {os.path.basename(video)}")

    preview = None
    if manual_crop:
        vsf = manual_crop
        log("[2/4] Dùng vùng crop thủ công.")
    else:
        log("[2/4] Tự động nhận diện vùng phụ đề...")
        import auto_crop
        r = auto_crop.detect_subtitle_region(video)
        vsf = r["vsf"]
        preview = auto_crop.draw_preview(r, PREVIEW_PATH)
        if on_preview:
            on_preview(preview)
        if r["detected"]:
            log(f"Đã nhận diện vùng sub (độ tin cậy {r['confidence']:.0%}): box={r['box']}")
        else:
            log("Không tìm thấy vùng sub rõ ràng, dùng dải dưới cùng làm mặc định. "
                "Nếu kết quả sai, bỏ chọn 'Tự nhận diện' và chỉnh tay.")

    log("[3/4] Trích xuất sub (VideoSubFinder) + OCR...")
    import headless
    stem = Path(video).stem
    headless.run_headless(video, vsf["top"], vsf["bottom"], vsf["left"], vsf["right"],
                          output_dir=os.path.join(VIDEO_DIR, f"{stem}_out"), skip_if_exists=False)

    log("[4/4] Lưu file SRT...")
    srt = str(Path(video).with_suffix(".srt"))
    if not os.path.exists(srt):
        raise RuntimeError("Không tạo được file .srt (xem log phía trên).")
    os.makedirs(DRIVE_SUB_DIR, exist_ok=True)
    drive_srt = os.path.join(DRIVE_SUB_DIR, os.path.basename(srt))
    shutil.copy(srt, drive_srt)
    log(f"Hoàn thành. SRT đã lưu lên Drive: {drive_srt}")
    return {"video": video, "srt": srt, "drive_srt": drive_srt, "preview": preview}
