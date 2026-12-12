"""Synthetic-video tests for auto_crop. Run: python tests/test_auto_crop.py"""
import os
import sys
import tempfile

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auto_crop

W, H, FPS, N = 1280, 720, 10, 200
LINES = ["Xin chao cac ban", "Hom nay troi dep qua nhi", "This is a longer subtitle line here", "OK"]


def make_video(path, sub_y=None, seed=0):
    """Moving noisy background; if sub_y is set, white outlined text appears in ~55% of frames."""
    rng = np.random.default_rng(seed)
    out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), FPS, (W, H))
    base = rng.integers(0, 255, (H // 8, W // 8, 3), dtype=np.uint8)
    base = cv2.resize(base, (W, H), interpolation=cv2.INTER_CUBIC)
    for i in range(N):
        frame = np.roll(base, i * 7, axis=1).copy()
        if sub_y is not None and (i // 10) % 20 < 11:
            text = LINES[(i // 10) % len(LINES)]
            size, _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.6, 4)
            x = (W - size[0]) // 2
            cv2.putText(frame, text, (x, sub_y), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 9)
            cv2.putText(frame, text, (x, sub_y), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 4)
        out.write(frame)
    out.release()


def test_detects_bottom_subtitle(tmp):
    path = os.path.join(tmp, "sub.avi")
    make_video(path, sub_y=640)
    r = auto_crop.detect_subtitle_region(path)
    x1, y1, x2, y2 = r["box"]
    print("bottom sub ->", r["box"], "confidence", round(r["confidence"], 2), "detected", r["detected"])
    assert r["detected"], "subtitle should be detected"
    assert y1 <= 600 and y2 >= 650, f"band must contain text rows (got {y1}-{y2})"
    assert y2 - y1 <= 0.3 * H, "band should be tight, not the whole frame"
    assert x1 <= 0.3 * W and x2 >= 0.7 * W, "band should span the text width"
    v = r["vsf"]
    assert abs(v["top"] - (H - y1) / H) < 1e-6 and abs(v["bottom"] - (H - y2) / H) < 1e-6
    assert 0 <= v["bottom"] < v["top"] <= 1 and 0 <= v["left"] < v["right"] <= 1


def test_detects_mid_subtitle(tmp):
    path = os.path.join(tmp, "mid.avi")
    make_video(path, sub_y=400)
    r = auto_crop.detect_subtitle_region(path)
    _, y1, _, y2 = r["box"]
    print("mid sub ->", r["box"], "confidence", round(r["confidence"], 2))
    assert r["detected"] and y1 <= 370 and y2 >= 410


def test_no_subtitle_falls_back(tmp):
    path = os.path.join(tmp, "none.avi")
    make_video(path, sub_y=None)
    r = auto_crop.detect_subtitle_region(path)
    print("no sub ->", r["box"], "confidence", round(r["confidence"], 2), "detected", r["detected"])
    assert not r["detected"]
    assert r["box"][1] == int(auto_crop.FALLBACK[0] * H)


def test_preview_written(tmp):
    path = os.path.join(tmp, "p.avi")
    make_video(path, sub_y=640)
    out = auto_crop.draw_preview(auto_crop.detect_subtitle_region(path), os.path.join(tmp, "p.jpg"))
    assert os.path.getsize(out) > 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn(tmp)
                print("PASS", name)
