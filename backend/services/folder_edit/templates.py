"""Ready-made templates. A template describes an editing style, and one learned from sample videos has the same fields."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .graphics import ASSETS

NUMBERS = "5011e1157a11"
ESTATE = "ba7d05a11d01"

BUILT_IN: list[dict[str, Any]] = [{
    "id": ESTATE, "name": "Bất động sản", "builtin": True, "created_at": 0, "videos": 0, "shot": None, "captions": None,
    "summary": "Người nói xen với bản đồ vệ tinh: tô ranh giới, vẽ tuyến đường, đo khoảng cách tới tiện ích. Thêm giá, số liệu, ảnh khu vực và zoom vào mặt ở câu chốt.",
    "layout": "bar", "theme": {"accent": "#F5AE1C", "strong": "#B3163A", "dark": "#121416", "dark2": "#2C3036"},
    "graphics": {"share": 0.6, "kinds": ["map", "nearby", "route", "road", "number", "bars", "compare", "photo", "list", "steps", "title"]},
    "transition": "leak", "headline": False, "facts": True, "keep": True,
    "outline": ("3 giây đầu: lợi ích, con số hoặc câu hỏi mạnh nhất. Ngay sau đó bay từ trên cao xuống khu vực để người xem biết đang nói về đâu. "
                "Đi từ rộng tới hẹp: tỉnh hoặc thành phố, khu vực, tuyến đường kết nối, tiện ích xung quanh, rồi tới chính bất động sản hay dự án. "
                "Tiếp theo là giá, diện tích, pháp lý, quy hoạch, mỗi ý một con số có nguồn. Nói cả rủi ro hoặc điều cần kiểm tra. Kết bằng một câu chốt và lời mời hành động."),
    "rules": ("Nhắc tới tỉnh, thành, quận, khu vực lần đầu thì \"map\". Hai đến bốn khu vực được so với nhau thì một \"map\" có nhiều nơi trong \"items\".\n"
              "Nói tới tiện ích, sân bay, trường, chợ, trung tâm, cảng gần đó thì \"nearby\", vị trí đang bán ở giữa, mỗi tiện ích hiện đúng lúc được nhắc. Video nói về một dự án mà không kể tiện ích thì vẫn nên có một \"nearby\" ở đoạn nói về đầu tư hoặc cho thuê.\n"
              "Nói đi từ đâu tới đâu, mất bao lâu thì \"route\". Nói tới vành đai, cao tốc, quốc lộ, metro thì \"road\".\n"
              "Giá, diện tích, phần trăm tăng thì \"number\"; giá nhiều khu hoặc nhiều năm thì \"bars\"; trước và sau, thuê và mua, hai khu thì \"compare\".\n"
              "Pháp lý, điều kiện, rủi ro thì \"list\"; tiến độ dự án, thủ tục, mốc quy hoạch thì \"steps\". Công trình có thật được nhắc tên thì \"photo\".\n"
              "Bản đồ chiếm khoảng một nửa số đồ họa. Không đặt hai bản đồ giống nhau liền nhau; khu vực đã giới thiệu thì lần sau chuyển sang tuyến đường, tiện ích hoặc con số.\n"
              "Người nói hiện ở câu mở đầu, lời khuyên, cảnh báo và câu kết. Câu chốt có người nói thì \"punch\".\n"
              "Tiêu đề hai tầng: dòng trên nhỏ nêu chủ đề, dòng dưới lớn là địa danh IN HOA hoặc con số. Bản đồ nền tối, đồ họa số liệu xen vài cái nền sáng.\n"
              "Quy hoạch và dự án chưa xong phải ghi rõ \"dự kiến\" hoặc \"quy hoạch\" ở dòng nhỏ. Không hứa lợi nhuận thay người nói."),
}, {
    "id": NUMBERS, "name": "Giải thích bằng số liệu", "builtin": True, "created_at": 0, "videos": 4, "shot": None, "captions": None,
    "summary": "Người nói kể liền mạch, hơn nửa thời lượng là đồ họa: số lớn, biểu đồ, bản đồ, ảnh. Vệt sáng cam khi chuyển cảnh, phụ đề có vạch vàng.",
    "layout": "bar", "theme": {"accent": "#F5AE1C", "strong": "#B3163A", "dark": "#121416", "dark2": "#2C3036"},
    "graphics": {"share": 0.6, "kinds": ["number", "map", "photo", "bars", "people", "compare", "list", "steps", "title"]},
    "transition": "leak", "headline": False, "facts": True, "keep": True,
    "outline": ("Mở đầu bằng một con số hoặc sự thật gây chú ý. Trong phút đầu nêu câu hỏi của cả video. "
                "Đặt bối cảnh: ở đâu, là ai, từ khi nào. Đi qua từng ý, ý nào cũng có số liệu và nguồn. "
                "Có một chỗ đảo ngược điều người xem đang nghĩ. Quay lại câu hỏi đầu video rồi kết bằng một câu lắng lại."),
    "rules": ("Người nói hiện ở câu mở đầu, câu hỏi, câu chuyển ý, câu bình luận và câu kết. Mỗi lần người nói hiện 2 đến 6 giây rồi lại tới đồ họa.\n"
              "Câu có con số thì đồ họa hiện đúng con số ấy: một số thì \"number\", nhiều số cùng loại thì \"bars\", hai vế thì \"compare\", phần trăm số người thì \"people\".\n"
              "Nhắc tới địa danh lần đầu thì \"map\". Nhắc tới người, công trình, thương hiệu có thật thì \"photo\".\n"
              "Tiêu đề hai tầng: dòng trên nhỏ, viết thường, nêu chủ đề; dòng dưới lớn, IN HOA hoặc là con số.\n"
              "Các đồ họa liền nhau nên khác loại. Khoảng một phần tư dùng nền sáng, còn lại nền tối."),
}]


def built_in(template_id: str) -> dict[str, Any] | None:
    return next((template for template in BUILT_IN if template["id"] == template_id), None)


def picture(template_id: str) -> Path | None:
    path = ASSETS / f"template-{template_id}.jpg"
    return path if built_in(template_id) and path.is_file() else None
