# Dựng tự động (folder edit)

Đưa nhiều clip thô vào, chọn một template, app tự lọc, nghe và nhờ AI dựng theo phong cách của template thành một video dọc 1080×1920. Trang nằm ở `/#/auto-edit`.

## Chạy trên Windows

Bấm đúp `start-windows.bat`. Lần đầu app tải Python, các gói cần thiết và ffmpeg vào chính thư mục này, không cài gì vào hệ thống.

App cần hai thứ:

- **AI dựng video**, chọn ngay trên trang Dựng tự động. AI nào trong bốn cái dưới đây cũng làm được từ đầu đến cuối (`writers.py`):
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
| Tìm thông tin | AI tìm số liệu thật về điều đang nói, chỉ giữ mục có trang nguồn thật | `research.py` |
| Lên bản dựng | AI chia cảnh, chọn lúc hiện người nói, đồ họa, từ khóa cần nhấn theo template; lời nói là lời thật trong clip, câu không tồn tại bị loại | `script.py` |
| Nói vấp | Bỏ "ờm", cụm từ nói lặp và đoạn model ngôn ngữ chỉ ra; cần thời gian từng từ, nên chỉ có với Whisper hoặc SenseVoice chạy trên máy | `stumbles.py` |
| Tìm hình | Model ngôn ngữ nêu câu cần hình và từ khóa, app tìm rồi nhờ model chọn hình khớp hoặc bỏ qua; thiếu hình thì vẫn dựng tiếp | `pictures.py` |
| Đồ họa | Vẽ số lớn, tiêu đề, biểu đồ, so sánh, danh sách, các bước, hình người, ảnh, bản đồ bằng Chromium trên máy | `graphics.py`, `maps.py`, `stage.html` |
| Dựng | Cắt lặng, đặt chữ lớn sau người, phụ đề theo từng từ, đổi clip HDR về màu thường, cân âm lượng, nhạc nền tự nhỏ khi có lời, tiếng động khi chuyển cảnh | `render.py` |

Kết quả từng bước được giữ lại trong `<data>/folder-edits/<id>/`, nên khi thử lại app làm tiếp từ chỗ dừng.
**Timeline**: kéo cảnh để đổi chỗ, kéo mép để cắt hoặc nới, cắt đôi tại vạch xanh, kéo chữ lớn, hình và tiếng động, hoàn tác bằng Ctrl+Z. Phụ đề đi theo lời nói nên không kéo được; sửa chữ ở danh sách cảnh bên dưới.
Trình phát luôn chiếu bản đã dựng. Thay đổi trên timeline chỉ có trong video sau khi bấm Dựng lại. Sau mỗi lần dựng, `job["timeline"]` ghi lại phần nào của clip nằm ở đâu để giao diện vẽ đúng thời lượng.

**Template** (`templates.py`, `study.py`, `learn.py`): một template mô tả phong cách dựng, gồm tỷ lệ và loại đồ họa, màu, kiểu phụ đề, chuyển cảnh, mạch kể và các quy tắc. Chọn template rồi đưa clip vào là đủ.

- Có sẵn "Giải thích bằng số liệu": người nói xen với đồ họa toàn màn hình, phụ đề lệch trái có vạch, vệt sáng khi chuyển cảnh.
- Học template mới từ 1 đến 6 video có cùng cách edit. App đo nhịp cắt, phụ đề và chuyển cảnh trên máy, rồi gửi ảnh chụp từ các video (không gửi video) cho AI đang chọn để tả điểm chung. AI cần xem được hình; nếu không, template chỉ có phần đo được và trang sẽ báo rõ. App không giữ lại video mẫu.
- Template học được áp dụng những gì app vẽ được. App không chép đúng phông chữ, hình 3D, hình vẽ riêng hay nhạc của mẫu.

**Số liệu phải có gốc**: con số trên đồ họa phải nằm trong lời nói của cảnh đó hoặc trong thông tin có nguồn, nếu không đồ họa bị bỏ. Claude và ChatGPT tự tìm trên web. Điều khoản của Google không cho chép kết quả tìm kiếm của Gemini vào video, nên Gemini, Antigravity và AI nào không tìm web được thì chọn từ các trang Wikipedia do app tải về. Không tìm được thì video vẫn dựng, chỉ dùng lời đã nói. Người dùng nên mở nguồn kiểm tra trước khi đăng.

**Bản đồ và ảnh thật**: địa điểm lấy từ Nominatim (© OpenStreetMap), ảnh vệ tinh từ EOX Sentinel-2 cloudless, ảnh người và công trình từ Wikimedia Commons; phần ghi công hiện trên hình khi giấy phép yêu cầu. Không tìm được thì đồ họa đó thành tiêu đề chữ.
Lần đầu dùng đồ họa, app tải Chromium về máy.

Cảnh đã dựng nằm trong `cache/`; khi dựng lại, app chỉ dựng những cảnh có thay đổi rồi ghép, không nén hình thêm lần nữa.
Nhạc nền và tiếng động có sẵn được tạo hoàn toàn bằng `scripts/make_folder_edit_sounds.py`, không dùng bản thu hay mẫu âm thanh nào của người khác.
Bộ dựng dùng một luồng việc duy nhất: các video xếp hàng, mỗi lúc dựng một video.

## Giới hạn

- Link Drive phải để công khai; thư mục con không được đọc; tối đa 60 tệp.
- Chế độ "Giữ hết lời" giữ mọi câu theo đúng thứ tự nói; AI chỉ được bỏ câu hỏng hoặc lặp.
- Kho hình không có ảnh sản phẩm của riêng bạn. App được dặn không tìm hình cho sản phẩm; hãy dùng nút tải tệp lên.
- Model chọn hình dựa trên tên và mô tả, không nhìn vào hình.
- Whisper thường tự bỏ qua tiếng "ờ" khi chép lời, nên những tiếng đó có thể vẫn còn trong video.
