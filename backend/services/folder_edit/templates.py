"""Ready-made templates. A template describes an editing style, and one learned from sample videos has the same fields."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .graphics import ASSETS

NUMBERS = "5011e1157a11"

BUILT_IN: list[dict[str, Any]] = [{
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
