"""agy_crop.py — a second opinion on the subtitle crop, from the Antigravity CLI (`agy`).

auto_crop gives a precise but sometimes wrong box. Here a few frames with that box drawn on
them are shown to `agy` (headless `agy -p`), which says whether the box is right and, if not,
proposes a corrected one. The answer is untrusted: it is parsed strictly and sanity-checked,
and callers keep the auto_crop box when anything fails.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

TIMEOUT = 120            # seconds for one agy call
SCALE = 1000             # agy answers in 0..1000 coordinates relative to the full frame

PROMPT = """You are checking the crop region for hard-coded (burned-in) subtitles in a video.
The files check_1.jpg, check_2.jpg, ... in the current folder are frames of the same video.
The green rectangle drawn on each frame is the current crop.
The crop must contain ALL subtitle text lines (including the longest ones) with a small margin, and as little else as possible.
Look at the images, then reply with ONLY one JSON object and no other text:
{"ok": true, "box": {"x1": 0, "y1": 0, "x2": 0, "y2": 0}}
Coordinates are integers from 0 to 1000 relative to the full frame: x counts from the LEFT edge, y counts from the TOP edge.
If the current crop is already good, set "ok" to true and repeat the current box.
Otherwise set "ok" to false and give the corrected box.
Current box: __BOX__"""


def available():
    return shutil.which("agy") is not None


def box_to_norm(box, width, height):
    """(x1, y1, x2, y2) pixels -> dict of 0..1000 integers."""
    x1, y1, x2, y2 = box
    return {"x1": round(x1 / width * SCALE), "y1": round(y1 / height * SCALE),
            "x2": round(x2 / width * SCALE), "y2": round(y2 / height * SCALE)}


def norm_to_vsf(box):
    """0..1000 box (y from the top) -> VideoSubFinder fractions (top/bottom measured from the bottom)."""
    return {"top": 1 - box["y1"] / SCALE, "bottom": 1 - box["y2"] / SCALE,
            "left": box["x1"] / SCALE, "right": box["x2"] / SCALE}


def parse_reply(text):
    """Extract and validate the JSON reply. Returns {"ok": bool, "box": {x1, y1, x2, y2}}."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        raise ValueError("agy không trả về JSON")
    try:
        data = json.loads(match.group(0))
        box = {k: data["box"][k] for k in ("x1", "y1", "x2", "y2")}
        ok = data["ok"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("JSON của agy thiếu trường hoặc sai định dạng")
    if not isinstance(ok, bool) or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box.values()):
        raise ValueError("JSON của agy có kiểu dữ liệu sai")
    box = {k: round(v) for k, v in box.items()}
    if not (0 <= box["x1"] < box["x2"] <= SCALE and 0 <= box["y1"] < box["y2"] <= SCALE):
        raise ValueError(f"Toạ độ agy trả về không hợp lệ: {box}")
    h, w = (box["y2"] - box["y1"]) / SCALE, (box["x2"] - box["x1"]) / SCALE
    if not (0.02 <= h <= 0.6 and w >= 0.2):
        raise ValueError(f"Vùng agy đề xuất không hợp lý (cao {h:.0%}, rộng {w:.0%})")
    return {"ok": ok, "box": box}


def refine(frames, box, timeout=TIMEOUT, on_proc=None):
    """Ask agy to check `box` (x1, y1, x2, y2 pixels) on `frames` (BGR images).

    Returns {"ok": bool, "vsf": dict}: ok=True means agy confirmed the box (vsf is that box),
    ok=False means agy proposes the returned vsf instead. Raises RuntimeError / ValueError on
    any failure (timeout, agy error, bad reply) so the caller can fall back.
    `on_proc(proc)` is called with the running process (None when done) so it can be stopped.
    """
    import auto_crop
    h, w = frames[0].shape[:2]
    with tempfile.TemporaryDirectory() as tmp:
        for i, frame in enumerate(frames, 1):
            auto_crop.draw_box(frame, box, os.path.join(tmp, f"check_{i}.jpg"))
        prompt = PROMPT.replace("__BOX__", json.dumps(box_to_norm(box, w, h)))
        cmd = ["agy", "-p", prompt, "--dangerously-skip-permissions", "--print-timeout", f"{timeout}s"]
        try:
            proc = subprocess.Popen(cmd, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except FileNotFoundError:
            raise RuntimeError("không tìm thấy lệnh agy")
        if on_proc:
            on_proc(proc)
        try:
            stdout, stderr = proc.communicate(timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise RuntimeError(f"agy không phản hồi trong {timeout}s")
        finally:
            if on_proc:
                on_proc(None)
    if proc.returncode != 0:
        tail = (stderr or "").strip().splitlines()[-1:] or ["không rõ lỗi"]
        raise RuntimeError(f"agy lỗi (mã {proc.returncode}): {tail[0]}")
    reply = parse_reply(stdout)
    return {"ok": reply["ok"], "vsf": norm_to_vsf(reply["box"])}
