"""app.py — Gradio UI for AutoVSF v2.0: paste a YouTube link, press Run, get an SRT."""
import contextlib
import queue
import threading

import gradio as gr

import pipeline

_lock = threading.Lock()


def _run_pipeline(url, auto, top, bottom, left, right):
    """Generator: streams (log_text, preview_image, srt_file) while the pipeline runs."""
    if not _lock.acquire(blocking=False):
        yield "Đang có một tác vụ khác chạy, hãy đợi nó xong.", None, None
        return
    try:
        manual = None if auto else {"top": top, "bottom": bottom, "left": left, "right": right}
        q = queue.Queue()
        lines, preview, srt = [], None, None

        def worker():
            try:
                with contextlib.redirect_stdout(pipeline.QueueWriter(q)):
                    result = pipeline.run(url, manual, log=print,
                                          on_preview=lambda p: q.put(("preview", p)))
                q.put(("done", result))
            except Exception as e:
                q.put(("error", f"LỖI: {e}"))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        while True:
            try:
                kind, val = q.get(timeout=1)
            except queue.Empty:
                if not t.is_alive():
                    break
                continue
            if kind == "log":
                pipeline.append_log(lines, val)
            elif kind == "preview":
                preview = val
            elif kind == "done":
                srt = val["drive_srt"]
                preview = val["preview"] or preview
            elif kind == "error":
                pipeline.append_log(lines, val)
            yield "\n".join(lines), preview, srt
        yield "\n".join(lines), preview, srt
    finally:
        _lock.release()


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
    gr.Markdown("# AutoVSF v2.0\nDán link YouTube, bấm **Chạy**. Tự động: tải video, nhận diện vùng sub, trích xuất, OCR, xuất SRT.")
    status = gr.Markdown(_auth_status())

    url = gr.Textbox(label="Link YouTube", placeholder="https://www.youtube.com/watch?v=...")
    auto = gr.Checkbox(value=True, label="Tự nhận diện vùng sub")
    with gr.Accordion("Chỉnh tay vùng crop (chỉ dùng khi bỏ chọn tự nhận diện)", open=False):
        top = gr.Slider(0, 1, value=0.3, step=0.01, label="Top (tính từ đáy khung hình)")
        bottom = gr.Slider(0, 1, value=0.0, step=0.01, label="Bottom (tính từ đáy khung hình)")
        left = gr.Slider(0, 1, value=0.0, step=0.01, label="Left")
        right = gr.Slider(0, 1, value=1.0, step=0.01, label="Right")
    run_btn = gr.Button("Chạy", variant="primary")

    log_box = gr.Textbox(label="Tiến trình", lines=16, max_lines=16, interactive=False, autoscroll=True)
    preview = gr.Image(label="Vùng sub nhận diện", type="filepath", interactive=False)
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

    run_inputs = [url, auto, top, bottom, left, right]
    run_outputs = [log_box, preview, srt_file]
    run_btn.click(_run_pipeline, run_inputs, run_outputs)
    url.submit(_run_pipeline, run_inputs, run_outputs)
    auth_btn.click(_auth_start, None, auth_url)
    auth_done.click(_auth_finish, auth_resp, auth_msg).then(_auth_status, None, status)

demo.queue()
