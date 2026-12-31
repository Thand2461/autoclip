# Dựng tự động (folder edit)

Đưa nhiều clip thô vào, app tự lọc, nghe, viết kịch bản và dựng thành một video dọc 1080×1920. Trang nằm ở `/#/auto-edit`.

## Chạy trên Windows

Bấm đúp `start-windows.bat`. Lần đầu app tải Python, các gói cần thiết và ffmpeg vào chính thư mục này, không cài gì vào hệ thống.

App cần hai thứ:

- **AI viết kịch bản**, chọn ngay trên trang Dựng tự động. AI nào trong bốn cái dưới đây cũng làm được từ đầu đến cuối (`writers.py`):
  - **ChatGPT**: đăng nhập bằng gói ChatGPT, hoặc dùng khóa API của OpenAI.
  - **Claude**: khóa API của Anthropic. Model mặc định `claude-opus-5-6` cần tài khoản cho phép lưu dữ liệu 30 ngày; nếu không thì chọn model khác trong Cài đặt.
  - **Gemini**: khóa API của Google AI Studio.
  - **Antigravity**: app chạy công cụ `agy` của Google trên máy ở chế độ không giao diện (`antigravity.py`). [Điều khoản](https://antigravity.google/terms) cho phép phần mềm khác gọi `agy` nguyên bản, nhưng cấm lấy tài khoản ra dùng ngoài `agy`, dùng `agy` làm cổng model chung, hoặc dùng chung một tài khoản cho nhiều người. Vì vậy app không đọc thông tin đăng nhập, và chỉ trang Dựng tự động dùng Antigravity.
- **Model nhận giọng nói**, chọn trong **Cài đặt**, để nghe clip: chạy trên máy (Whisper, SenseVoice) hoặc dùng dịch vụ cloud. Với tiếng Việt nên dùng Whisper `large-v3-turbo` (khoảng 1,6 GB); các bản `tiny`, `base`, `small` chép sai nhiều.

**Kho hình** nằm ngay trên trang Dựng tự động. Có khóa miễn phí của [Pexels](https://www.pexels.com/api/) thì app tìm cả video dọc lẫn ảnh. Không có khóa, app chỉ tìm ảnh thuộc phạm vi công cộng ở Openverse, và Openverse giới hạn 10 lượt tìm mỗi ngày cho người dùng không đăng ký.

## Các bước

| Bước | Việc làm | Mã nguồn |
|---|---|---|
| Lọc | Bỏ tệp không phải video, clip không có tiếng, clip trùng; nhận ra clip đã có sẵn phụ đề | `runner.py` |
| Nghe | Chép lời bằng model đã chọn, hoặc dùng tệp `.srt` cùng tên; chia thành câu ngắn, bỏ câu chép sai điển hình | `media.py` |
| Viết | Model ngôn ngữ chọn và sắp xếp các câu có thật; câu không tồn tại bị loại | `script.py` |
| Nói vấp | Bỏ "ờm", cụm từ nói lặp và đoạn model ngôn ngữ chỉ ra; cần thời gian từng từ, nên chỉ có với Whisper hoặc SenseVoice chạy trên máy | `stumbles.py` |
| Tìm hình | Model ngôn ngữ nêu câu cần hình và từ khóa, app tìm rồi nhờ model chọn hình khớp hoặc bỏ qua; thiếu hình thì vẫn dựng tiếp | `pictures.py` |
| Dựng | Cắt lặng, đặt chữ lớn sau người, phụ đề theo từng từ, đổi clip HDR về màu thường, cân âm lượng, nhạc nền tự nhỏ khi có lời, tiếng động khi chuyển cảnh | `render.py` |

Kết quả từng bước được giữ lại trong `<data>/folder-edits/<id>/`, nên khi thử lại app làm tiếp từ chỗ dừng.
**Timeline**: kéo cảnh để đổi chỗ, kéo mép để cắt hoặc nới, cắt đôi tại vạch xanh, kéo chữ lớn, hình và tiếng động, hoàn tác bằng Ctrl+Z. Phụ đề đi theo lời nói nên không kéo được; sửa chữ ở danh sách cảnh bên dưới.
Trình phát luôn chiếu bản đã dựng. Thay đổi trên timeline chỉ có trong video sau khi bấm Dựng lại. Sau mỗi lần dựng, `job["timeline"]` ghi lại phần nào của clip nằm ở đâu để giao diện vẽ đúng thời lượng.

**Học từ video mẫu** (`learn.py`): app đo nhịp cắt, vị trí, cỡ, màu chữ, màu nhấn, nền chữ và số từ mỗi lần hiện của một video mẫu. Phép đo chạy trên máy, không gọi model AI và không giữ lại video mẫu.
Nhịp cắt được áp bằng cách đổi cỡ khung tại chỗ bắt đầu một câu hoặc một từ. App chỉ chọn giữa chữ thường và chữ hẹp, không nhận ra đúng phông của mẫu, và không học hiệu ứng chuyển cảnh, màu phim hay nhạc; phụ đề phải nằm giữa khung và đứng yên một chỗ.
Cảnh đã dựng nằm trong `cache/`; khi dựng lại, app chỉ dựng những cảnh có thay đổi rồi ghép, không nén hình thêm lần nữa.
Nhạc nền và tiếng động có sẵn được tạo hoàn toàn bằng `scripts/make_folder_edit_sounds.py`, không dùng bản thu hay mẫu âm thanh nào của người khác.
Bộ dựng dùng một luồng việc duy nhất: các video xếp hàng, mỗi lúc dựng một video.

## Giới hạn

- Link Drive phải để công khai; thư mục con không được đọc; tối đa 60 tệp.
- Chưa học kiểu dựng từ video mẫu.
- Kho hình không có ảnh sản phẩm của riêng bạn. App được dặn không tìm hình cho sản phẩm; hãy dùng nút tải tệp lên.
- Model chọn hình dựa trên tên và mô tả, không nhìn vào hình.
- Whisper thường tự bỏ qua tiếng "ờ" khi chép lời, nên những tiếng đó có thể vẫn còn trong video.
