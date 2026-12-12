# ytvsf-colab

Từ link YouTube đến file phụ đề SRT, chạy trên Google Colab. Dán link vào giao diện Gradio, bấm **Chạy**.

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/lionc2240/ytvsf-colab/blob/main/YTVSF_Colab_Edition.ipynb)

## Quy trình tự động
1. Tải video bằng yt-dlp (720p, dùng cookies YouTube).
2. Tự nhận diện vùng phụ đề: lấy 40 khung hình, tìm các dòng chữ, bỏ phiếu theo hàng pixel để tìm dải sub, tính toạ độ crop (`auto_crop.py`).
3. Trích xuất sub bằng VideoSubFinder, rồi OCR bằng Google Drive API.
4. Lưu SRT lên Drive (`AutoVSF/Subtitles/`) và cho tải trong giao diện.

Nếu nhận diện sai, bỏ chọn "Tự nhận diện vùng sub" và chỉnh tay.

## Cách dùng
1. Mở notebook bằng nút Colab ở trên và chạy lần lượt 4 bước.
2. Cần chuẩn bị:
   - Cookies YouTube: [youtube-cookies.md](docs/youtube-cookies.md)
   - `credentials.json` cho OCR: [google-cloud-ocr.md](docs/google-cloud-ocr.md)
3. Lần đầu, xác thực Google trong mục **Xác thực Google OCR** của giao diện (chỉ một lần).

## Cấu trúc
| File | Vai trò |
|---|---|
| `YTVSF_Colab_Edition.ipynb` | Notebook chạy trên Colab |
| `app.py` | Giao diện Gradio |
| `pipeline.py` | Tải, crop, OCR, lưu SRT, xác thực Google |
| `auto_crop.py` | Nhận diện vùng sub |
| `headless.py`, `ocr.py`, `config.py`, `install.sh` | Engine VideoSubFinder + OCR |
| `tests/` | `python tests/test_pipeline.py`, `python tests/test_auto_crop.py` (cần opencv) |

Không commit `credentials.json`, `token.json`, `settings.json` (đã có trong `.gitignore`).
