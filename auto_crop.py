"""Auto-detect the hard-subtitle region of a video (classical image processing, no model).

Idea: sample frames across the video, find wide, text-line-like boxes in each frame,
then vote on which rows contain such boxes most often. Subtitles reappear at the same
rows throughout the video, while scene content does not, so the vote peak is the sub band.
"""
import cv2
import numpy as np

WORK_WIDTH = 640          # frames are downscaled to this width for speed
MIN_FRACTION = 0.15       # min share of frames that must show text at the peak row
FALLBACK = (0.75, 1.0, 0.05, 0.95)   # (y1, y2, x1, x2) as fractions of the frame, bottom strip


def _sample_frames(video_path, n_samples, margin=0.05):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        raise RuntimeError("Cannot read frame count of video")
    idxs = np.linspace(total * margin, total * (1 - margin) - 1, n_samples).astype(int)
    frames = []
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, frame = cap.read()
        if ok:
            frames.append(frame)
    cap.release()
    if not frames:
        raise RuntimeError("Could not read any frame from video")
    return frames


def _text_line_boxes(gray):
    """Return [(x1, y1, x2, y2)] of wide text-line-like boxes in a grayscale frame."""
    h, w = gray.shape
    edges = cv2.morphologyEx(cv2.GaussianBlur(gray, (3, 3), 0), cv2.MORPH_GRADIENT,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, binary = cv2.threshold(edges, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    merged = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (int(0.04 * w), 3)))
    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if not (0.015 * h <= bh <= 0.12 * h) or bw < 0.08 * w or bw / bh < 3:
            continue
        if binary[y:y + bh, x:x + bw].mean() / 255 < 0.08:   # too empty to be text
            continue
        boxes.append((x, y, x + bw, y + bh))
    return boxes


def detect_subtitle_region(video_path, n_samples=40):
    """Find the subtitle band of a video.

    Returns a dict with:
      detected   - False when no persistent text band was found (fallback strip is used)
      confidence - share of sampled frames showing text at the best row (0..1)
      box        - (x1, y1, x2, y2) in original-resolution pixels
      vsf        - dict(top, bottom, left, right) in run_headless / VideoSubFinder convention
      frame      - a sampled BGR frame at original resolution (for preview)
      sub_frames - up to 3 frames that show text in the band (or spread over the video if none)
    """
    frames = _sample_frames(video_path, n_samples)
    oh, ow = frames[0].shape[:2]
    scale = WORK_WIDTH / ow
    wh, ww = int(oh * scale), WORK_WIDTH

    row_votes = np.zeros(wh)
    all_boxes = []                     # per frame list of boxes
    for f in frames:
        gray = cv2.cvtColor(cv2.resize(f, (ww, wh)), cv2.COLOR_BGR2GRAY)
        boxes = _text_line_boxes(gray)
        all_boxes.append(boxes)
        covered = np.zeros(wh, bool)
        for _, y1, _, y2 in boxes:
            covered[y1:y2] = True
        row_votes += covered
    row_score = row_votes / len(frames)

    peak = int(row_score.argmax())
    confidence = float(row_score[peak])
    detected = confidence >= MIN_FRACTION

    if detected:
        keep = row_score >= 0.4 * confidence
        y1 = y2 = peak
        while y1 > 0 and keep[y1 - 1]:
            y1 -= 1
        while y2 < wh - 1 and keep[y2 + 1]:
            y2 += 1
        xs1, xs2, hit_frames = [], [], []
        for fi, boxes in enumerate(all_boxes):
            for bx1, by1, bx2, by2 in boxes:
                if by1 >= y1 - 2 and by2 <= y2 + 2:
                    xs1.append(bx1)
                    xs2.append(bx2)
                    if not hit_frames or hit_frames[-1] != fi:
                        hit_frames.append(fi)
        x1 = int(np.percentile(xs1, 1)) if xs1 else int(0.05 * ww)
        x2 = int(np.percentile(xs2, 99)) if xs2 else int(0.95 * ww)
        pad_y, pad_x = int(0.015 * wh), int(0.04 * ww)
        y1, y2 = max(0, y1 - pad_y), min(wh, y2 + pad_y)
        x1, x2 = max(0, x1 - pad_x), min(ww, x2 + pad_x)
        box = tuple(int(v / scale) for v in (x1, y1, x2, y2))
    else:
        hit_frames = []
        fy1, fy2, fx1, fx2 = FALLBACK
        box = (int(fx1 * ow), int(fy1 * oh), int(fx2 * ow), int(fy2 * oh))

    # up to 3 frames spread over those that show subtitles (or over the whole video if none)
    pool = hit_frames or list(range(len(frames)))
    picks = sorted({pool[int(i * (len(pool) - 1) / 2)] for i in range(3)}) if len(pool) > 1 else pool

    bx1, by1, bx2, by2 = box
    bx2, by2 = min(bx2, ow), min(by2, oh)
    return {
        "detected": detected,
        "confidence": confidence,
        "box": (bx1, by1, bx2, by2),
        "vsf": {
            "top": (oh - by1) / oh,
            "bottom": (oh - by2) / oh,
            "left": bx1 / ow,
            "right": bx2 / ow,
        },
        "frame": frames[len(frames) // 2],
        "sub_frames": [frames[i] for i in picks],
    }


def draw_box(frame, box, out_path):
    """Save a copy of `frame` with the (x1, y1, x2, y2) box drawn on it."""
    img = frame.copy()
    x1, y1, x2, y2 = box
    cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), max(2, img.shape[1] // 400))
    cv2.imwrite(out_path, img)
    return out_path


def draw_preview(result, out_path):
    """Save a preview image with the detected box drawn on a sample frame."""
    return draw_box(result["frame"], result["box"], out_path)


def middle_frame(video_path):
    """A frame from the middle of the video, at original resolution (for manual crop preview)."""
    frames = _sample_frames(video_path, 5)
    return frames[len(frames) // 2]
