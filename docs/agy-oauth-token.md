# Lấy antigravity-oauth-token và settings.json

Mục lục:
- [Bước 1: Lấy 2 file](#lay-file)
- [Bước 2: Lưu vào Drive](#luu-drive)
- [Bước 3: Copy vào Colab](#copy-colab)
- [Kiểm tra token và xử lý lỗi](#kiem-tra-token)

<a id="lay-file"></a>
## Bước 1: Lấy 2 file `antigravity-oauth-token` và `settings.json`

- **Cách 1:**
  - **Windows**:
    + `"C:\Users\Admin\.gemini\antigravity-cli\antigravity-oauth-token"`
    + `"C:\Users\Admin\.gemini\antigravity-cli\settings.json"`
  - **Linux:**
    +  `~/.gemini/antigravity-cli/antigravity-oauth-token`
    +  `~/.gemini/antigravity-cli/settings.json`

- **Cách 2** - **Colab** đã đăng nhập:
  + `/root/.gemini/antigravity-cli/antigravity-oauth-token`
  + `/root/.gemini/antigravity-cli/settings.json`

Lưu ý: không chia sẻ token công khai.

<a id="luu-drive"></a>
## Bước 2: Lưu sẵn 2 file vào Drive

Đặt vào `/content/drive/MyDrive/antigravity-cli/`

<a id="copy-colab"></a>
## Bước 3: Copy vào `/root/.gemini/antigravity-cli`

Chạy cell "Bước 3: Copy `antigravity-oauth-token` và `settings.json` từ Drive" trong notebook.

<a id="kiem-tra-token"></a>
## Kiểm tra token và xử lý lỗi

Nếu cell báo không tìm thấy file:
- Tên file phải đúng `antigravity-oauth-token` và `settings.json` (không có đuôi thừa).
- Thư mục trên Drive phải đúng `MyDrive/antigravity-cli/` (không lồng thêm thư mục).
- Đã chạy cell mount Google Drive trước đó chưa.
