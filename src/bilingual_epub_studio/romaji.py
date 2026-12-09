"""Kana -> Hepburn romaji (traditional macrons: ā ī ū ē ō)."""

from __future__ import annotations

_BASE = {
    "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o",
    "カ": "ka", "キ": "ki", "ク": "ku", "ケ": "ke", "コ": "ko",
    "サ": "sa", "シ": "shi", "ス": "su", "セ": "se", "ソ": "so",
    "タ": "ta", "チ": "chi", "ツ": "tsu", "テ": "te", "ト": "to",
    "ナ": "na", "ニ": "ni", "ヌ": "nu", "ネ": "ne", "ノ": "no",
    "ハ": "ha", "ヒ": "hi", "フ": "fu", "ヘ": "he", "ホ": "ho",
    "マ": "ma", "ミ": "mi", "ム": "mu", "メ": "me", "モ": "mo",
    "ヤ": "ya", "ユ": "yu", "ヨ": "yo",
    "ラ": "ra", "リ": "ri", "ル": "ru", "レ": "re", "ロ": "ro",
    "ワ": "wa", "ヰ": "i", "ヱ": "e", "ヲ": "o",
    "ガ": "ga", "ギ": "gi", "グ": "gu", "ゲ": "ge", "ゴ": "go",
    "ザ": "za", "ジ": "ji", "ズ": "zu", "ゼ": "ze", "ゾ": "zo",
    "ダ": "da", "ヂ": "ji", "ヅ": "zu", "デ": "de", "ド": "do",
    "バ": "ba", "ビ": "bi", "ブ": "bu", "ベ": "be", "ボ": "bo",
    "パ": "pa", "ピ": "pi", "プ": "pu", "ペ": "pe", "ポ": "po",
    "ヴ": "vu", "ヵ": "ka", "ヶ": "ke",
    "ァ": "a", "ィ": "i", "ゥ": "u", "ェ": "e", "ォ": "o",
    "ャ": "ya", "ュ": "yu", "ョ": "yo", "ヮ": "wa",
}
_COMBO = {
    "キャ": "kya", "キュ": "kyu", "キョ": "kyo", "シャ": "sha", "シュ": "shu", "ショ": "sho",
    "チャ": "cha", "チュ": "chu", "チョ": "cho", "ニャ": "nya", "ニュ": "nyu", "ニョ": "nyo",
    "ヒャ": "hya", "ヒュ": "hyu", "ヒョ": "hyo", "ミャ": "mya", "ミュ": "myu", "ミョ": "myo",
    "リャ": "rya", "リュ": "ryu", "リョ": "ryo", "ギャ": "gya", "ギュ": "gyu", "ギョ": "gyo",
    "ジャ": "ja", "ジュ": "ju", "ジョ": "jo", "ヂャ": "ja", "ヂュ": "ju", "ヂョ": "jo",
    "ビャ": "bya", "ビュ": "byu", "ビョ": "byo", "ピャ": "pya", "ピュ": "pyu", "ピョ": "pyo",
    "ウィ": "wi", "ウェ": "we", "ウォ": "wo", "ヴァ": "va", "ヴィ": "vi", "ヴェ": "ve", "ヴォ": "vo",
    "ファ": "fa", "フィ": "fi", "フェ": "fe", "フォ": "fo", "フュ": "fyu",
    "ティ": "ti", "ディ": "di", "デュ": "dyu", "トゥ": "tu", "ドゥ": "du",
    "シェ": "she", "ジェ": "je", "チェ": "che", "ツァ": "tsa", "ツィ": "tsi", "ツェ": "tse", "ツォ": "tso",
    "イェ": "ye", "クァ": "kwa", "クィ": "kwi", "クェ": "kwe", "クォ": "kwo", "グァ": "gwa",
}
_MACRON = {"a": "ā", "i": "ī", "u": "ū", "e": "ē", "o": "ō"}
_SMALL = set("ァィゥェォャュョヮ")


def hira_to_kata(s: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "\u3041" <= c <= "\u3096" else c for c in s)


def kata_to_hira(s: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in s)


def is_kana(c: str) -> bool:
    return "\u3041" <= c <= "\u30ff" and c not in "・"


def to_romaji(kana: str) -> str:
    """Convert kana (hiragana and/or katakana) to macron Hepburn."""
    s = hira_to_kata(kana)
    out: list[str] = []  # syllables
    i, n = 0, len(s)
    sokuon = False
    while i < n:
        c = s[i]
        if c == "ッ":
            sokuon = True
            i += 1
            continue
        if c == "ー":
            if out and out[-1] and out[-1][-1] in "aiueoāīūēō":
                last = out[-1]
                if last[-1] in _MACRON:
                    out[-1] = last[:-1] + _MACRON[last[-1]]
            i += 1
            continue
        if c == "ン":
            out.append("n")
            i += 1
            continue
        pair = s[i:i + 2]
        if pair in _COMBO:
            rom, step = _COMBO[pair], 2
        elif c in _BASE:
            rom, step = _BASE[c], 1
            if i + 1 < n and s[i + 1] in _SMALL and c + s[i + 1] not in _COMBO:
                # unknown small-kana combo: fall back to the small kana alone
                pass
        else:
            out.append(c)
            i += 1
            sokuon = False
            continue
        if sokuon:
            rom = ("t" + rom) if rom.startswith("ch") else (rom[0] + rom)
            sokuon = False
        # long vowels
        prev = out[-1] if out else ""
        if len(rom) == 1 and prev and prev[-1] in "aiueo" and prev != "n":
            v = prev[-1]
            if (v == "a" and rom == "a") or (v == "u" and rom == "u") \
                    or (v == "e" and rom == "e") or (v == "o" and rom in ("o", "u")):
                out[-1] = prev[:-1] + _MACRON[v]
                i += step
                continue
            if v == "o" and rom == "u":  # unreachable (handled above), kept for clarity
                pass
        out.append(rom)
        i += step
    # n before vowel / y -> n'
    res: list[str] = []
    for idx, syl in enumerate(out):
        if syl == "n" and idx + 1 < len(out) and out[idx + 1] and out[idx + 1][0] in "aiueoyāīūēō":
            res.append("n'")
        else:
            res.append(syl)
    return "".join(res)
