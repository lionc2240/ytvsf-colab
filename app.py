"""app.py — Gradio UI for AutoVSF v2.0: paste a YouTube link, press Run, get an SRT.

The UI only *watches* a background Job (see pipeline.Job), so reloading the page reconnects
to the running job, and the crop can be corrected and re-run without downloading again.
"""
import time

import gradio as gr

import pipeline

job = pipeline.Job()
SLIDER_KEYS = ("top", "bottom", "left", "right")


def _videos_update():
    return gr.update(choices=pipeline.list_videos())


def _tick(snap, seen):
    """Build one UI update from a job snapshot. Sliders are only touched when a new crop arrives."""
    vsf = snap["vsf"]
    if vsf and snap["vsf_seq"] != seen:
        seen = snap["vsf_seq"]
        sliders = [gr.update(value=round(vsf[k], 3)) for k in SLIDER_KEYS]
    else:
        sliders = [gr.update() for _ in SLIDER_KEYS]
    return seen, (snap["log"], snap["status"], snap["preview"], snap["srt"], *sliders)


def _watch():
    """Stream the job state to the UI until it finishes (also used on page load to reconnect)."""
    seen = -1
    while True:
        snap = job.snapshot()
        seen, out = _tick(snap, seen)
        yield (*out, gr.update())
        if not snap["running"]:
            break
        time.sleep(1)
    yield (*out, _videos_update())


def _start_auto(url, video, pause, ai_check=False):
    if not job.start(lambda j: pipeline.run_auto(j, url, video or None, pause, ai_check)):
        job.log("Đang có tác vụ chạy, đang theo dõi tác vụ đó.")
    yield from _watch()


def _start_manual(video, top, bottom, left, right):
    vsf = dict(zip(SLIDER_KEYS, (top, bottom, left, right)))
    if not job.start(lambda j: pipeline.run_manual(j, video or job.video, vsf)):
        job.log("Đang có tác vụ chạy, đang theo dõi tác vụ đó.")
    yield from _watch()


def _stop():
    job.cancel()


def _slider_preview(video, top, bottom, left, right):
    """Redraw the crop box on the video frame while the user drags a slider."""
    video = video or job.video
    if not video:
        return gr.update()
    try:
        return pipeline.preview_for(video, dict(zip(SLIDER_KEYS, (top, bottom, left, right))))
    except Exception:
        return gr.update()      # invalid box or unreadable video: keep the old preview


def _auth_start():
    try:
        return pipeline.auth_start()
    except Exception as e:
        return f"LỖI: {e}"


def _auth_finish(response_url):
    try:
        return pipeline.auth_finish(response_url)
    except Exception as e:
        return f"LỖI: {e}"


def _auth_status():
    return "Đã xác thực Google." if pipeline.token_ready() else "Chưa xác thực Google (làm một lần ở mục bên dưới)."


with gr.Blocks(title="AutoVSF v2.0") as demo:
    gr.Markdown("# AutoVSF v2.0\nDán link YouTube, bấm **Chạy tự động**: tải video, nhận diện vùng sub, trích xuất, OCR, xuất SRT.")
    auth_status = gr.Markdown(_auth_status())

    with gr.Row():
        url = gr.Textbox(label="Link YouTube", placeholder="https://www.youtube.com/watch?v=...", scale=3)
        videos = gr.Dropdown(choices=pipeline.list_videos(), value=None, scale=2,
                             label="Hoặc chọn video đã tải (bỏ qua link, không tải lại)")
        refresh_btn = gr.Button("Làm mới danh sách", scale=1)
    pause = gr.Checkbox(value=False, label="Dừng sau khi nhận diện để tôi kiểm tra vùng crop trước khi trích xuất")
    ai_check = gr.Checkbox(value=False, label="Nhờ AI (agy) kiểm tra vùng crop "
                           "(tự bật khi độ tin cậy thấp; cần chạy cell cài agy)")
    with gr.Row():
        run_btn = gr.Button("Chạy tự động", variant="primary")
        stop_btn = gr.Button("Dừng", variant="stop")

    status_box = gr.Textbox(label="Trạng thái (giai đoạn | thời gian | số ảnh sub | tiến độ)", interactive=False)
    log_box = gr.Textbox(label="Tiến trình", lines=14, max_lines=14, interactive=False, autoscroll=True)

    preview = gr.Image(label="Vùng sub (khung xanh)", type="filepath", interactive=False)
    with gr.Accordion("Chỉnh vùng crop (nếu nhận diện sai: bấm Dừng, chỉnh, rồi chạy lại)", open=True):
        top = gr.Slider(0, 1, value=0.3, step=0.01, label="Top (mép trên, tính từ đáy khung hình)")
        bottom = gr.Slider(0, 1, value=0.0, step=0.01, label="Bottom (mép dưới, tính từ đáy khung hình)")
        left = gr.Slider(0, 1, value=0.0, step=0.01, label="Left")
        right = gr.Slider(0, 1, value=1.0, step=0.01, label="Right")
        manual_btn = gr.Button("Chạy với vùng crop này (dùng lại video đã tải)")
    srt_file = gr.File(label="File SRT", interactive=False)

    with gr.Accordion("Xác thực Google OCR (chỉ làm một lần)", open=False):
        gr.Markdown("1. Bấm **Lấy link xác thực**, mở link, đăng nhập và chọn Allow.\n"
                    "2. Trình duyệt sẽ báo lỗi trang localhost: copy **toàn bộ URL** của trang lỗi đó.\n"
                    "3. Dán vào ô bên dưới và bấm **Hoàn tất**.\n\n"
                    "Cần có `credentials.json` trong thư mục `AutoVSF/ytvsf-colab/` trên Drive. "
                    "[Hướng dẫn](https://github.com/lionc2240/ytvsf-colab/blob/main/docs/google-cloud-ocr.md#upload-credentials)")
        auth_btn = gr.Button("Lấy link xác thực")
        auth_url = gr.Textbox(label="Link xác thực", interactive=False)
        auth_resp = gr.Textbox(label="Dán URL trang lỗi localhost vào đây")
        auth_done = gr.Button("Hoàn tất")
        auth_msg = gr.Textbox(label="Kết quả", interactive=False)

    watch_outputs = [log_box, status_box, preview, srt_file, top, bottom, left, right, videos]
    slider_inputs = [videos, top, bottom, left, right]

    run_btn.click(_start_auto, [url, videos, pause, ai_check], watch_outputs)
    url.submit(_start_auto, [url, videos, pause, ai_check], watch_outputs)
    manual_btn.click(_start_manual, slider_inputs, watch_outputs)
    stop_btn.click(_stop, None, None)
    refresh_btn.click(_videos_update, None, videos)
    demo.load(_watch, None, watch_outputs)

    for s in (top, bottom, left, right):
        s.release(_slider_preview, slider_inputs, preview)

    auth_btn.click(_auth_start, None, auth_url)
    auth_done.click(_auth_finish, auth_resp, auth_msg).then(_auth_status, None, auth_status)

try:
    demo.queue(default_concurrency_limit=None)   # watchers must not block each other (page reload)
except TypeError:
    demo.queue()
