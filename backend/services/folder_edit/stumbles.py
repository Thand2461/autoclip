"""Hesitations and repeated starts, found from the time of every spoken word."""
from __future__ import annotations

import re
from typing import Any

FILLERS = {"ờ", "ờm", "ừm", "ưm", "ơm", "ờờ", "uh", "uhm", "um", "umm", "erm"}
_NUMBERS = {"không", "một", "hai", "ba", "bốn", "năm", "lăm", "sáu", "bảy", "tám", "chín", "mười", "mươi", "mốt",
            "trăm", "nghìn", "ngàn", "triệu", "tỷ", "rưỡi", "linh", "lẻ"}
# Words that carry no emphasis, so saying one twice in a row is a stumble.
_LINKS = {"mà", "là", "thì", "để", "và", "của", "có", "cái", "cho", "với", "nhưng", "em", "bên", "the", "a", "to", "and"}
MAX_REPEAT = 6


def norm(word: str) -> str:
    return re.sub(r"\W+", "", word.lower())


def automatic(words: list[str]) -> set[int]:
    """Indexes of sounds like "ờm" and of the first copy of a phrase said twice in a row.

    One repeated word is normal in Vietnamese ("rất rất", "xinh xinh") unless it only links others ("mà mà"), and repeated numbers can be a size
    ("ba mươi ba mươi"), so both stay.
    """
    keys = [norm(word) for word in words]
    cut = {i for i, key in enumerate(keys) if key in FILLERS}
    left = [i for i in range(len(keys)) if i not in cut and keys[i]]
    at = 0
    while at < len(left):
        for size in range(min(MAX_REPEAT, (len(left) - at) // 2), 0, -1):
            first = [keys[i] for i in left[at:at + size]]
            if first != [keys[i] for i in left[at + size:at + 2 * size]] or (len(set(first)) == 1 and first[0] not in _LINKS):
                continue
            if all(key in _NUMBERS for key in first) or any(c.isdigit() for key in first for c in key):
                continue
            cut.update(range(left[at], left[at + size]))
            at += size - 1
            break
        at += 1
    return cut


def phrase(words: list[str], text: Any) -> set[int]:
    """Indexes of the first place where the exact words of ``text`` occur."""
    keys, wanted = [norm(word) for word in words], [norm(word) for word in str(text).split()]
    wanted = [key for key in wanted if key]
    for i in range(len(keys) - len(wanted) + 1 if wanted else 0):
        if keys[i:i + len(wanted)] == wanted:
            return set(range(i, i + len(wanted)))
    return set()


def spans(words: list[dict[str, Any]], cut: set[int]) -> list[dict[str, Any]]:
    """Time to remove for each run of cut words, up to the start of the next word that stays."""
    result, i = [], 0
    while i < len(words):
        if i not in cut:
            i += 1
            continue
        first = i
        while i < len(words) and i in cut:
            i += 1
        end = words[i]["start"] if i < len(words) and words[i]["start"] - words[i - 1]["end"] < 1 else words[i - 1]["end"]
        result.append({"start": words[first]["start"], "end": round(end, 3), "text": " ".join(w["text"] for w in words[first:i])})
    return result


def subtract(parts: list[tuple[float, float]], cuts: list[dict[str, Any]]) -> list[tuple[float, float]]:
    for cut in cuts:
        parts = [piece for a, b in parts for piece in ((a, min(b, cut["start"])), (max(a, cut["end"]), b)) if piece[1] - piece[0] >= 0.08]
    return parts
