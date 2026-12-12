# Thiết lập YouTube cookies

Mục lục:
- [Lấy file cookies](#lay-cookies)
- [Vị trí và tên file](#vi-tri-file)
- [Xử lý lỗi](#xu-ly-loi)

<a id="lay-cookies"></a>
## Lấy file cookies

1. Dùng extension Get cookies.txt **LOCALLY**.
2. Tải file cookies từ youtube về.

<a id="vi-tri-file"></a>
## Vị trí và tên file

Upload vào thư mục gốc Drive (hoặc trực tiếp tại cell bước 1 trong notebook).
Tên file bắt buộc đúng: `www.youtube.com_cookies.txt`, đường dẫn đầy đủ `/content/drive/MyDrive/www.youtube.com_cookies.txt`.

<a id="xu-ly-loi"></a>
## Xử lý lỗi

- Cell báo "Không tìm thấy file cookies": upload lại file đúng tên ở trên.
- Cell tải video báo chưa chạy bước 1: chạy lại cell kết nối Drive và kiểm tra cookies trước.
- Cookies hết hạn: xuất lại file mới và ghi đè lên file cũ.
