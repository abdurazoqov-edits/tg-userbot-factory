"""
Mukammal soat shriftlari, ajratgichlar va ramkalar kutubxonasi.
Unicode bazasidagi barcha 67 ta raqam yozuvlari + bezakli uslublar +
dunyo yozuvlari + kombinasiyali chiziqlar + Rim/Brayl/CJK/Koreys + maxsus shrift.
"""

from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from config import DEFAULT_TZ_NAME, TZ, WEEKDAYS_UZ

ASCII_DIGITS = "0123456789"


def _range_digits(start: int) -> str:
    return "".join(chr(start + i) for i in range(10))


def _combining_fn(mark: str) -> Callable[[str], str]:
    def apply(s: str) -> str:
        return "".join((ch + mark) if ch.isdigit() else ch for ch in s)
    return apply


_ROMAN_MAP = [
    (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
    (5, "V"), (4, "IV"), (1, "I"),
]


def _to_roman(n: int) -> str:
    if n == 0:
        return "0"
    out = []
    for val, sym in _ROMAN_MAP:
        while n >= val:
            out.append(sym)
            n -= val
    return "".join(out)


def _table_fn(digits: str) -> Callable[[str], str]:
    tbl = str.maketrans(ASCII_DIGITS, digits)
    def apply(s: str) -> str:
        return s.translate(tbl)
    return apply


def _seq_fn(chars: List[str]) -> Callable[[str], str]:
    tbl = {str(i): chars[i] for i in range(10)}
    def apply(s: str) -> str:
        return "".join(tbl.get(ch, ch) for ch in s)
    return apply


# (id, label, digits_or_none, converter_fn)
_RAW_FONTS: List[Tuple[str, str, Optional[str], Callable[[str], str]]] = []


def _add_digits(fid: str, label: str, digits: str):
    assert len(digits) == 10, f"Font {fid} must have 10 digits, got {len(digits)}"
    _RAW_FONTS.append((fid, label, digits, _table_fn(digits)))


def _add_seq(fid: str, label: str, chars: List[str]):
    assert len(chars) == 10, f"Font {fid} must have 10 items"
    _RAW_FONTS.append((fid, label, None, _seq_fn(chars)))


def _add_fn(fid: str, label: str, fn: Callable[[str], str]):
    _RAW_FONTS.append((fid, label, None, fn))


# ===== 1. Eng ommabop va hamma qurilmada chiroyli ko'rinadigan shriftlar =====
_add_digits("normal", "Oddiy (Standart)", "0123456789")
_add_digits("bold", "Bold (Qalin)", _range_digits(0x1D7CE))
_add_digits("sans_bold", "Sans Bold", _range_digits(0x1D7EC))
_add_digits("sans", "Sans-Serif", _range_digits(0x1D7E2))
_add_digits("double_struck", "Double-Struck", _range_digits(0x1D7D8))
_add_digits("monospace", "Monospace (Kod)", _range_digits(0x1D7F6))
_add_digits("fullwidth", "Fullwidth (Keng)", _range_digits(0xFF10))
_add_digits("segmented", "Digital LCD (7-seg)", _range_digits(0x1FBF0))
_add_digits("superscript", "Yuqori indeks", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_add_digits("subscript", "Quyi indeks", "₀₁₂₃₄₅₆₇₈₉")

# ===== 2. Doira, qavs va ramkali raqamlar =====
_add_digits("circled", "Doira (Oq)", "⓪①②③④⑤⑥⑦⑧⑨")
_add_digits("neg_circled", "Doira (Qora)", "⓿❶❷❸❹❺❻❼❽❾")
_add_digits("double_circled", "Qo'sh doira", "⓪⓵⓶⓷⓸⓹⓺⓻⓼⓽")
_add_digits("sans_circled", "Sans doira (Oq)", "🄋➀➁➂➃➄➅➆➇➈")
_add_digits("sans_neg_circled", "Sans doira (Qora)", "🄌➊➋➌➍➎➏➐➑➒")
_add_digits("parenthesized", "Qavsli", "0⑴⑵⑶⑷⑸⑹⑺⑻⑼")
_add_digits("period", "Nuqtali", "🄀⒈⒉⒊⒋⒌⒍⒎⒏⒐")
_add_digits("comma", "Vergulli", _range_digits(0x1F101))
_add_seq("tiny_sup_box", "Mini + nuqta", ["⁰·", "¹·", "²·", "³·", "⁴·", "⁵·", "⁶·", "⁷·", "⁸·", "⁹·"])
_add_seq("wide_dot", "Keng nuqta", ["0.", "1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9."])

# ===== 3. Kombi-bezaklar (chiziq, nuqta, ustki/ostki chiziq) =====
_add_fn("underline", "Ostki chiziq", _combining_fn("\u0332"))
_add_fn("dbl_underline", "Qo'sh ostki chiziq", _combining_fn("\u0333"))
_add_fn("strikethrough", "Ustidan chizilgan", _combining_fn("\u0336"))
_add_fn("slash", "Qiya chiziq", _combining_fn("\u0337"))
_add_fn("overline", "Ustki chiziq", _combining_fn("\u0305"))
_add_fn("dbl_overline", "Qo'sh ustki chiziq", _combining_fn("\u033F"))
_add_fn("dot_above", "Ustki nuqta", _combining_fn("\u0307"))
_add_fn("dot_below", "Ostki nuqta", _combining_fn("\u0323"))
_add_fn("ring_above", "Ustki halqa", _combining_fn("\u030A"))
_add_fn("tilde_mid", "To'lqin chiziq", _combining_fn("\u0334"))

# ===== 4. Maxsus yozuvlar (Rim, Brayl, Osiyo yozuvlari) =====
_add_fn("roman", "Rim (Katta)", lambda s: s)  # format_time ichida maxsus ishlaydi
_add_fn("roman_small", "Rim (Kichik)", lambda s: s)
_add_digits("braille", "Brayl shrifti", "⠚⠁⠃⠉⠙⠑⠋⠛⠓⠊")
_add_digits("cjk", "Xitoy / Yapon (CJK)", "〇一二三四五六七八九")
_add_digits("cjk_fin_simp", "Xitoy Moliyaviy (S)", "零壹贰叁肆伍陆柒捌玖")
_add_digits("cjk_fin_trad", "Xitoy Moliyaviy (T)", "零壹貳參肆伍陸柒捌玖")
_add_digits("daiji", "Yapon Daiji", "〇壱弐参四五六七八九")
_add_digits("hangul", "Koreys (Hangul)", "영일이삼사오육칠팔구")
_add_digits("suzhou", "Suzhou raqamlari", "〇〡〢〣〤〥〦〧〨〩")
_add_digits("spaced", "Ochiq / Bo'shliq", "0123456789")  # format_time da ajratiladi

# ===== 5. Mashhur Arab, Fors, Osiyo va dunyo yozuvlari =====
_add_digits("arabic", "Arab (Arabic-Indic)", _range_digits(0x0660))
_add_digits("persian", "Fors (Extended Arabic)", _range_digits(0x06F0))
_add_digits("devanagari", "Hind (Devanagari)", _range_digits(0x0966))
_add_digits("bengali", "Bengal", _range_digits(0x09E6))
_add_digits("gurmukhi", "Gurmukhi (Panjob)", _range_digits(0x0A66))
_add_digits("gujarati", "Gujarat", _range_digits(0x0AE6))
_add_digits("oriya", "Oriya (Odia)", _range_digits(0x0B66))
_add_digits("tamil", "Tamil", _range_digits(0x0BE6))
_add_digits("telugu", "Telugu", _range_digits(0x0C66))
_add_digits("kannada", "Kannada", _range_digits(0x0CE6))
_add_digits("malayalam", "Malayalam", _range_digits(0x0D66))
_add_digits("sinhala", "Sinhala Lith", _range_digits(0x0DE6))
_add_digits("thai", "Tailand (Thai)", _range_digits(0x0E50))
_add_digits("lao", "Laos (Lao)", _range_digits(0x0ED0))
_add_digits("tibetan", "Tibet (Tibetan)", _range_digits(0x0F20))
_add_digits("myanmar", "Myanma (Burma)", _range_digits(0x1040))
_add_digits("myanmar_shan", "Myanma Shan", _range_digits(0x1090))
_add_digits("myanmar_tai", "Myanma Tai Laing", _range_digits(0xA9F0))
_add_digits("khmer", "Kmer (Kambodja)", _range_digits(0x17E0))
_add_digits("mongolian", "Mo'g'ul (Mongolian)", _range_digits(0x1810))

# ===== 6. Qadimiy va noyob dunyo alifbolari (barcha Unicode Nd skriptlar) =====
_add_digits("adlam", "Adlam", _range_digits(0x1E950))
_add_digits("ahom", "Ahom", _range_digits(0x11730))
_add_digits("balinese", "Balinez (Bali)", _range_digits(0x1B50))
_add_digits("bhaiksuki", "Bhaiksuki", _range_digits(0x11C50))
_add_digits("brahmi", "Brahmi", _range_digits(0x11066))
_add_digits("chakma", "Chakma", _range_digits(0x11136))
_add_digits("cham", "Cham", _range_digits(0xAA50))
_add_digits("dives_akuru", "Dives Akuru", _range_digits(0x11950))
_add_digits("gunjala_gondi", "Gunjala Gondi", _range_digits(0x11DA0))
_add_digits("hanifi_rohingya", "Hanifi Rohingya", _range_digits(0x10D30))
_add_digits("javanese", "Yava (Javanese)", _range_digits(0xA9D0))
_add_digits("kawi", "Kawi", _range_digits(0x11F50))
_add_digits("kayah_li", "Kayah Li", _range_digits(0xA900))
_add_digits("khudawadi", "Khudawadi", _range_digits(0x112F0))
_add_digits("lepcha", "Lepcha", _range_digits(0x1C40))
_add_digits("limbu", "Limbu", _range_digits(0x1946))
_add_digits("masaram_gondi", "Masaram Gondi", _range_digits(0x11D50))
_add_digits("meetei_mayek", "Meetei Mayek", _range_digits(0xABF0))
_add_digits("modi", "Modi", _range_digits(0x11650))
_add_digits("mro", "Mro", _range_digits(0x16A60))
_add_digits("nag_mundari", "Nag Mundari", _range_digits(0x1E4F0))
_add_digits("new_tai_lue", "New Tai Lue", _range_digits(0x19D0))
_add_digits("newa", "Newa", _range_digits(0x11450))
_add_digits("nko", "NKo", _range_digits(0x07C0))
_add_digits("nyiakeng", "Nyiakeng Hmong", _range_digits(0x1E140))
_add_digits("ol_chiki", "Ol Chiki", _range_digits(0x1C50))
_add_digits("osmanya", "Osmanya", _range_digits(0x104A0))
_add_digits("pahawh_hmong", "Pahawh Hmong", _range_digits(0x16B50))
_add_digits("saurashtra", "Saurashtra", _range_digits(0xA8D0))
_add_digits("sharada", "Sharada", _range_digits(0x111D0))
_add_digits("sora_sompeng", "Sora Sompeng", _range_digits(0x110F0))
_add_digits("sundanese", "Sundan (Sundanese)", _range_digits(0x1BB0))
_add_digits("tai_tham_hora", "Tai Tham Hora", _range_digits(0x1A80))
_add_digits("tai_tham_tham", "Tai Tham Tham", _range_digits(0x1A90))
_add_digits("takri", "Takri", _range_digits(0x116C0))
_add_digits("tangsa", "Tangsa", _range_digits(0x16AC0))
_add_digits("tirhuta", "Tirhuta", _range_digits(0x114D0))
_add_digits("vai", "Vai", _range_digits(0xA620))
_add_digits("wancho", "Wancho", _range_digits(0x1E2F0))
_add_digits("warang_citi", "Warang Citi", _range_digits(0x118E0))

# ===== 7. Foydalanuvchi kiritgan maxsus raqamlar =====
_add_fn("custom", "Maxsus (O'zingiz kiritgan)", lambda s: s)

# Tez qidiruv uchun indeks
FONTS: List[Tuple[str, str]] = [(fid, lbl) for fid, lbl, _, _ in _RAW_FONTS]
FONT_MAP: Dict[str, Tuple[str, Optional[str], Callable[[str], str]]] = {
    fid: (lbl, digits, fn) for fid, lbl, digits, fn in _RAW_FONTS
}
FONT_COUNT = len(FONTS)


# ===== Ajratgichlar (soat va daqiqa orasiga) =====
SEPARATORS: List[Tuple[str, str, str]] = [
    ("colon", "Ikki nuqta (:)", ":"),
    ("ratio", "Nisbat (∶)", "∶"),
    ("dot", "Nuqta (.)", "."),
    ("middot", "O'rta nuqta (·)", "·"),
    ("bullet", "Qalin nuqta (•)", "•"),
    ("dash", "Tire (-)", "-"),
    ("mdash", "Uzun tire (—)", "—"),
    ("pipe", "Vertikal (|)", "|"),
    ("slash", "Slesh (/)", "/"),
    ("space", "Bo'shliq ( )", " "),
    ("colon_sp", "Bo'shliqli ( : )", " : "),
    ("dot_sp", "Bo'shliqli ( . )", " . "),
    ("full_colon", "Keng ikki nuqta (：)", "："),
    ("small_colon", "Kichik ikki nuqta (﹕)", "﹕"),
    ("deg", "Daraja (°)", "°"),
    ("star", "Yulduz (✦)", "✦"),
    ("none", "Ajratgichsiz", ""),
]
SEP_MAP: Dict[str, Tuple[str, str]] = {sid: (lbl, ch) for sid, lbl, ch in SEPARATORS}


# ===== Ramkalar / qavslar (emojisiz, toza tipografiya) =====
FRAMES: List[Tuple[str, str, str, str]] = [
    ("none", "Ramkasiz", "", ""),
    ("square", "[ 12:30 ]", "[", "]"),
    ("round", "( 12:30 )", "(", ")"),
    ("curly", "{ 12:30 }", "{", "}"),
    ("guillemet", "« 12:30 »", "«", "»"),
    ("corner", "「12:30」", "「", "」"),
    ("dbl_corner", "『12:30』", "『", "』"),
    ("angle", "⟨12:30⟩", "⟨", "⟩"),
    ("lenticular", "【12:30】", "【", "】"),
    ("tortoise", "〔12:30〕", "〔", "〕"),
    ("white_sq", "〖12:30〗", "〖", "〗"),
    ("pipe", "| 12:30 |", "| ", " |"),
    ("dbl_pipe", "‖ 12:30 ‖", "‖ ", " ‖"),
    ("dash", "— 12:30 —", "— ", " —"),
    ("bullet", "• 12:30 •", "• ", " •"),
    ("tilde", "~ 12:30 ~", "~ ", " ~"),
    ("star", "✦ 12:30 ✦", "✦ ", " ✦"),
    ("diamond", "◆ 12:30 ◆", "◆ ", " ◆"),
    ("tri", "▸ 12:30 ◂", "▸ ", " ◂"),
    ("deg", "° 12:30 °", "°", "°"),
    ("slash", "/ 12:30 /", "/ ", " /"),
    ("dot_line", "· 12:30 ·", "· ", " ·"),
]
FRAME_MAP: Dict[str, Tuple[str, str, str]] = {fid: (lbl, l, r) for fid, lbl, l, r in FRAMES}


def get_tz(tz_name: str):
    try:
        return ZoneInfo(tz_name or DEFAULT_TZ_NAME)
    except Exception:
        return TZ


def stylize_digits(text: str, font_id: str, custom_digits: str = "") -> str:
    """Faqat raqamlarni tanlangan shriftga o'giradi."""
    if font_id == "custom" and custom_digits:
        chars = list(custom_digits)
        if len(chars) >= 10:
            tbl = {str(i): chars[i] for i in range(10)}
            return "".join(tbl.get(ch, ch) for ch in text)
        return text
    if font_id == "spaced":
        return " ".join(text)
    entry = FONT_MAP.get(font_id)
    if not entry:
        return text
    _, _, fn = entry
    return fn(text)


def font_label(font_id: str) -> str:
    entry = FONT_MAP.get(font_id)
    return entry[0] if entry else font_id


def sep_label(sep_id: str) -> str:
    entry = SEP_MAP.get(sep_id)
    return entry[0] if entry else sep_id


def frame_label(frame_id: str) -> str:
    entry = FRAME_MAP.get(frame_id)
    return entry[0] if entry else frame_id


def format_clock(
    dt: datetime,
    font_id: str = "normal",
    sep_id: str = "colon",
    frame_id: str = "none",
    fmt: str = "24",
    custom_digits: str = "",
) -> str:
    """Berilgan datetime ni tanlangan shrift, ajratgich, ramka va formatda soat satriga aylantiradi."""
    hour = dt.hour
    minute = dt.minute
    ampm = ""
    if fmt in ("12", "12ap"):
        ampm = " AM" if hour < 12 else " PM"
        hour12 = hour % 12 or 12
        hh = f"{hour12:02d}"
    else:
        hh = f"{hour:02d}"
    mm = f"{minute:02d}"

    sep = SEP_MAP.get(sep_id, ("", ":"))[1]
    left, right = FRAME_MAP.get(frame_id, ("", "", ""))[1:]

    if font_id == "roman":
        core = f"{_to_roman(int(hh))}{sep}{_to_roman(minute)}"
    elif font_id == "roman_small":
        core = f"{_to_roman(int(hh)).lower()}{sep}{_to_roman(minute).lower()}"
    elif font_id == "spaced":
        core = f"{' '.join(hh)}{sep}{' '.join(mm)}"
    else:
        core = f"{stylize_digits(hh, font_id, custom_digits)}{sep}{stylize_digits(mm, font_id, custom_digits)}"

    if fmt == "12ap":
        core += ampm

    return f"{left}{core}{right}"


def preview_font(font_id: str, dt: datetime, custom_digits: str = "") -> str:
    """Tugma va ro'yxatlarda soat ko'rinishini qisqa ko'rsatish."""
    return format_clock(dt, font_id=font_id, sep_id="colon", frame_id="none", fmt="24", custom_digits=custom_digits)


def build_profile_value(
    mode: str,
    clock: str,
    text: str,
    limit: int,
    template: str = "",
    dt: Optional[datetime] = None,
) -> str:
    """
    Ism yoki Bio uchun yakuniy matnni tayyorlaydi (limitdan oshmaydigan qilib).
    Agar template berilgan bo'lsa: {time}, {text}, {date}, {day}, {weekday} almashtiriladi.
    """
    if template:
        if dt is None:
            dt = datetime.now(get_tz(DEFAULT_TZ_NAME))
        wd = WEEKDAYS_UZ[dt.weekday()]
        rendered = (
            template
            .replace("{time}", clock)
            .replace("{text}", text or "")
            .replace("{date}", dt.strftime("%d.%m.%Y"))
            .replace("{day}", dt.strftime("%d.%m"))
            .replace("{weekday}", wd)
            .replace("{ampm}", "AM" if dt.hour < 12 else "PM")
        )
        return rendered.strip()[:limit]

    if mode == "only" or not text:
        return clock[:limit]
    max_text = max(limit - len(clock) - 1, 0)
    trimmed = text[:max_text].rstrip()
    if not trimmed:
        return clock[:limit]
    if mode == "before":
        return f"{clock} {trimmed}"
    return f"{trimmed} {clock}"
