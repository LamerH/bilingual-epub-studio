from lxml import etree

from bilingual_epub_studio.align import align
from bilingual_epub_studio.romaji import to_romaji
from bilingual_epub_studio.ruby import Annotator, NS
from bilingual_epub_studio.xmlfix import parse_xhtml, serialize_xhtml, strict_check


def test_romaji_macrons():
    assert to_romaji("おおさか") == "ōsaka"
    assert to_romaji("がっこう") == "gakkō"
    assert to_romaji("ゆうき") == "yūki"
    assert to_romaji("きょう") == "kyō"
    assert to_romaji("ほんや") == "hon'ya"
    assert to_romaji("ほにゃ") == "honya"
    assert to_romaji("しんあい") == "shin'ai"
    assert to_romaji("コーヒー") == "kōhī"
    assert to_romaji("まっちゃ") == "matcha"
    assert to_romaji("せんせい") == "sensei"


def test_repair_stray_br():
    raw = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body>'
           "<div><p><br/></p><br/></br><p>x<br>y</p><script src='a.js'></script></div></body></html>").encode()
    assert strict_check(raw) is not None
    pr = parse_xhtml(raw)
    out = serialize_xhtml(pr.root)
    assert strict_check(out) is None
    assert b"<script src=\"a.js\"></script>" in out
    assert pr.notes


def test_align_merge_and_gap():
    a = ["我喜欢苹果", "今天天气很好", "我们去公园玩吧", "再见"]
    b = ["我喜欢吃苹果", "今天天气非常好", "多余的一行完全无关", "我们去公园玩吧", "再见"]
    pairs = align(a, b)
    mapping = {tuple(p.a): tuple(p.b) for p in pairs if p.a and p.b}
    assert mapping[(0,)] == (0,) and mapping[(2,)] == (3,) and mapping[(3,)] == (4,)


def test_annotator_keeps_existing_ruby():
    xml = (f'<p xmlns="{NS[1:-1]}"><span class="koboSpan">食べる</span>'
           '<ruby><span class="koboSpan">宮</span><rt>みや</rt></ruby>'
           '<span class="koboSpan">は今日も学校へ行く</span></p>')
    p = etree.fromstring(xml)
    Annotator().annotate(p)
    rts = [r.text for r in p.iter(NS + "rt")]
    assert "みや" in rts and "ta" in rts and "kyō" in rts and "gakkō" in rts
