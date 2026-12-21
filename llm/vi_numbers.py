"""Đọc số nguyên tiếng Việt và kiểm tra một đoạn đã chuẩn hóa có đọc đúng từng số của bản gốc không.

Không bắt VAI đọc theo một cách duy nhất: chấp nhận các biến thể phổ biến (nghìn/ngàn, linh/lẻ,
mốt/một, lăm/năm, tư/bốn, bỏ "không trăm", "rưỡi", đọc từng chữ số với số dài).
"""
from __future__ import annotations

import re
import unicodedata

DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
SCALES = ["", "nghìn", "triệu", "tỷ"]

ALT = {
    "nghìn": "(?:nghìn|ngàn)",
    "linh": "(?:linh|lẻ)",
    "mốt": "(?:mốt|một)",
    "lăm": "(?:lăm|năm)",
    "tư": "(?:tư|bốn)",
    "tỷ": "(?:tỷ|tỉ)",
}


def _read_triple(n: int, full: bool) -> list[str]:
    """0 <= n < 1000. full=True khi đứng sau một bậc lớn hơn (cần 'không trăm', 'linh')."""
    h, t, u = n // 100, (n // 10) % 10, n % 10
    out: list[str] = []
    if h or full:
        out += [DIGITS[h], "trăm"]
    if t == 0:
        if u and (h or full):
            out.append("linh")
        if u:
            out.append(DIGITS[u])
    elif t == 1:
        out.append("mười")
        if u:
            out.append("lăm" if u == 5 else DIGITS[u])
    else:
        out += [DIGITS[t], "mươi"]
        if u == 1:
            out.append("mốt")
        elif u == 4:
            out.append("tư")
        elif u == 5:
            out.append("lăm")
        elif u:
            out.append(DIGITS[u])
    return out


def read_int(n: int) -> str:
    """Cách đọc chuẩn: 2019 -> 'hai nghìn không trăm mười chín'."""
    if n == 0:
        return "không"
    groups = []
    while n:
        groups.append(n % 1000)
        n //= 1000
    words: list[str] = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        if g == 0:
            continue
        words += _read_triple(g, full=bool(words))
        if i:
            words.append(SCALES[i] if i < len(SCALES) else "tỷ")
    return " ".join(words)


def _pattern_from_words(words: list[str]) -> str:
    out = ""
    i = 0
    while i < len(words):
        # "không trăm" giữa số có thể bỏ: "hai nghìn mười chín", "hai nghìn lẻ năm"
        if i > 0 and words[i] == "không" and i + 1 < len(words) and words[i + 1] == "trăm":
            out += r"(?:không\s+trăm\s+)?"
            i += 2
            continue
        out += ALT.get(words[i], re.escape(words[i])) + r"\s+"
        i += 1
    return out[:-3]  # bỏ \s+ cuối


def number_patterns(n: int) -> list[str]:
    pats = [_pattern_from_words(read_int(n).split())]
    if n < 10:
        pats.append({1: "nhất", 2: "nhì", 4: "tư"}.get(n, DIGITS[n]))
    # 1500 -> "một nghìn rưỡi", 1500000 -> "một triệu rưỡi"
    for scale_i, unit in ((2, 10**6), (1, 10**3)):
        if n > unit and n % unit == unit // 2 and n // unit < 1000:
            pats.append(_pattern_from_words(read_int(n // unit).split() + [SCALES[scale_i]]) + r"\s+rưỡi")
    if n >= 100:
        pats.append(r"\s+".join(DIGITS[int(d)] for d in str(n)))  # đọc từng chữ số
    return pats


_GROUPED = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?![.,]?\d)")


def source_numbers(text: str) -> list[tuple[str, int]]:
    """(dạng gốc, giá trị) cho mỗi số trong văn bản: '80.000'/'80,000' là một số; phần thập phân
    ('1,5') và chữ số rời ('3h30', '30/4') được đọc riêng từng cụm."""
    out: list[tuple[str, int]] = []
    for m in re.finditer(r"\d[\d.,]*\d|\d", text):
        tok = m.group(0)
        if _GROUPED.fullmatch(tok):
            out.append((tok, int(re.sub(r"[.,]", "", tok))))
            continue
        runs = re.findall(r"\d+", tok)
        dec = re.fullmatch(r"(\d+)[.,](\d+)", tok)
        if dec:  # số thập phân: chỉ kiểm phần nguyên (phần lẻ có thể đọc 'rưỡi', 'phẩy năm'...)
            runs = [dec.group(1)]
        out += [(r, int(r)) for r in runs if len(r) <= 12]
    return out


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return " " + re.sub(r"\s+", " ", text).strip() + " "


def wrong_numbers(src: str, dst: str) -> list[str]:
    """Các số trong src không tìm thấy cách đọc đúng trong dst."""
    target = clean(dst)
    errors = []
    for raw, value in source_numbers(src):
        pats = number_patterns(value)
        if raw.isdigit() and ((len(raw) > 1 and raw[0] == "0") or len(raw) >= 7):
            # số điện thoại, mã số: đọc từng chữ số, giữ số 0 đầu
            pats = [r"\s+".join(DIGITS[int(d)] for d in raw)] + ([] if raw[0] == "0" else pats)
        if not any(re.search(r"\s" + p + r"(?=\s)", target) for p in pats):
            errors.append(f"{raw} (đọc đúng: \"{read_int(value)}\")")
    return errors
