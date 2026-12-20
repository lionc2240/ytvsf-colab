# ytvsf-colab

Từ link YouTube đến file phụ đề SRT, chạy trên Google Colab. Dán link vào giao diện Gradio, bấm **Chạy tự động**.

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/lionc2240/ytvsf-colab/blob/main/YTVSF_Colab_Edition.ipynb)

## Quy trình tự động
1. Tải video bằng yt-dlp (720p, dùng cookies YouTube).
2. Tự nhận diện vùng phụ đề: lấy 40 khung hình, tìm các dòng chữ, bỏ phiếu theo hàng pixel để tìm dải sub, tính toạ độ crop (`auto_crop.py`).
3. Trích xuất sub bằng VideoSubFinder, rồi OCR bằng Google Drive API.
4. Lưu SRT lên Drive (`AutoVSF/Subtitles/`) và cho tải trong giao diện.

Trong giao diện:
- **Dừng**: dừng bất cứ lúc nào (tải video, quét VSF hoặc OCR).
- **Crop sai?** Bấm Dừng, kéo 4 slider (ảnh xem trước có khung xanh cập nhật khi thả slider), bấm **Chạy với vùng crop này**. Video không bị tải lại. Hoặc tick "Dừng sau khi nhận diện" để kiểm tra trước khi trích xuất.
- **Theo dõi**: dòng trạng thái cập nhật mỗi giây (giai đoạn, thời gian đã trôi, số ảnh sub, % quét, tiến độ OCR).
- **AI kiểm tra crop (tuỳ chọn)**: tick "Nhờ AI (agy) kiểm tra vùng crop" để gửi 3 khung hình có vẽ khung crop cho `agy`; AI xác nhận hoặc đề xuất vùng khác. Tự bật khi độ tin cậy của auto_crop thấp (< 30%) hoặc không thấy sub. Nếu `agy` lỗi, hết giờ hoặc trả kết quả vô lý thì giữ vùng của auto_crop. Cần chạy Bước 3b/3c (cài `agy`, copy token: [agy-oauth-token.md](docs/agy-oauth-token.md)).
- **Video đã tải**: chọn từ danh sách để chạy lại mà không tải lại.
- **Tải lại trang**: tiến trình chạy ở server nên trang tự nối lại vào job đang chạy.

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
| `agy_crop.py` | AI (`agy -p`) kiểm tra / chỉnh vùng crop |
| `headless.py`, `ocr.py`, `config.py`, `install.sh` | Engine VideoSubFinder + OCR |
| `tests/` | `python tests/test_pipeline.py`, `python tests/test_app_logic.py`, `python tests/test_agy_crop.py`, `python tests/test_auto_crop.py` (cần opencv) |

Không commit `credentials.json`, `token.json`, `settings.json` (đã có trong `.gitignore`).
