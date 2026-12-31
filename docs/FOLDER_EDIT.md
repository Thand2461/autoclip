# Dựng tự động (folder edit)

Đưa nhiều clip thô vào, app tự lọc, nghe, viết kịch bản và dựng thành một video dọc 1080×1920. Trang nằm ở `/#/auto-edit`.

## Chạy trên Windows

Bấm đúp `start-windows.bat`. Lần đầu app tải Python, các gói cần thiết và ffmpeg vào chính thư mục này, không cài gì vào hệ thống.

Trong **Cài đặt**, chọn hai model:

- **Model ngôn ngữ** để viết kịch bản.
- **Model nhận giọng nói** để nghe clip: chạy trên máy (Whisper, SenseVoice) hoặc dùng dịch vụ cloud.

## Các bước

| Bước | Việc làm | Mã nguồn |
|---|---|---|
| Lọc | Bỏ tệp không phải video, clip không có tiếng, clip trùng; nhận ra clip đã có sẵn phụ đề | `runner.py` |
| Nghe | Chép lời bằng model đã chọn, hoặc dùng tệp `.srt` cùng tên; chia thành câu ngắn, bỏ câu chép sai điển hình | `media.py` |
| Viết | Model ngôn ngữ chọn và sắp xếp các câu có thật; câu không tồn tại bị loại | `script.py` |
| Dựng | Cắt lặng, đặt chữ lớn sau người, phụ đề theo từng từ, nhạc nền tự nhỏ khi có lời | `render.py` |

Kết quả từng bước được giữ lại trong `<data>/folder-edits/<id>/`, nên khi thử lại app làm tiếp từ chỗ dừng.
Bộ dựng dùng một luồng việc duy nhất: các video xếp hàng, mỗi lúc dựng một video.

## Giới hạn

- Link Drive phải để công khai; thư mục con không được đọc; tối đa 60 tệp.
- Chưa tự tìm hình trên mạng và chưa học kiểu dựng từ video mẫu.
- Điểm cắt bám theo câu do model nhận giọng nói trả về; câu nói vấp nằm giữa một câu vẫn có thể còn.
