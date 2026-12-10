import zipfile
from pathlib import Path

from lxml import etree

from bilingual_epub_studio.align import align, align_multilingual
from bilingual_epub_studio.epubio import Epub, validate
from bilingual_epub_studio.merge import Options, merge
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


def test_align_multilingual_ja_zh():
    zh = [
        "一周一次，每次三小时。",
        "我会付给她五千圆。",
        "「宫城，拿这个的下一集给我。」",
        "「你自己拿啦。」",
    ]
    ja = [
        "週に一回、三時間。",
        "五千円を払う。",
        "「宮城、これの次の巻を取って」",
        "「自分で取ってよ」",
    ]
    pairs = align_multilingual(zh, ja, mode="ja-zh")
    mapping = {tuple(p.a): tuple(p.b) for p in pairs if p.a and p.b}
    assert mapping[(0,)] == (0,)
    assert mapping[(1,)] == (1,)
    assert mapping[(2,)] == (2,)
    assert mapping[(3,)] == (3,)


def test_align_multilingual_en_zh_with_anchor():
    en = [
        "Once a week, for three hours.",
        "I pay her 5000 yen.",
        '"Miyagi, hand me the next volume."',
        '"Get it yourself!"',
    ]
    zh = [
        "一周一次，每次三小时。",
        "我会付给她5000圆。",
        "「宫城，把下一卷递给我。」",
        "「你自己拿！」",
    ]
    pairs = align_multilingual(en, zh, mode="en-zh", anchors=[(1, 1)])
    mapping = {tuple(p.a): tuple(p.b) for p in pairs if p.a and p.b}
    assert mapping[(0,)] == (0,)
    assert mapping[(1,)] == (1,)
    assert mapping[(2,)] == (2,)
    assert mapping[(3,)] == (3,)


def test_annotator_keeps_existing_ruby():
    xml = (f'<p xmlns="{NS[1:-1]}"><span class="koboSpan">食べる</span>'
           '<ruby><span class="koboSpan">宮</span><rt>みや</rt></ruby>'
           '<span class="koboSpan">は今日も学校へ行く</span></p>')
    p = etree.fromstring(xml)
    Annotator().annotate(p)
    rts = [r.text for r in p.iter(NS + "rt")]
    assert "みや" in rts and "ta" in rts and "kyō" in rts and "gakkō" in rts


def _make_mini_epub(path: Path, chapters: list[tuple[str, str]]) -> None:
    manifest_items = "\n".join(
        f'<item id="ch{i}" href="text/{name}" media-type="application/xhtml+xml"/>'
        for i, (name, _) in enumerate(chapters, 1)
    )
    spine_items = "\n".join(f'<itemref idref="ch{i}"/>' for i in range(1, len(chapters) + 1))
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test</dc:title></metadata>'
        f'<manifest>{manifest_items}</manifest><spine>{spine_items}</spine></package>'
    )
    container = (
        '<?xml version="1.0"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        '</rootfiles></container>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        for name, body in chapters:
            xhtml = (
                '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE html>'
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Ch</title></head>'
                f'<body>{body}</body></html>'
            )
            z.writestr(f"OEBPS/text/{name}", xhtml)


def test_embed_mode_filters_bilingual_source_and_style(tmp_path: Path):
    base_ep = tmp_path / "good_zh.epub"
    sec_ep = tmp_path / "bilingual_ja_badzh.epub"
    out_ep = tmp_path / "out.epub"

    zh_body = (
        "<p>其实也没有非要仙台同学不可的理由。</p>"
        "<p>一周一次，每次三小时。</p>"
        "<p>我会付给她五千圆。</p>"
        "<p>「宫城，拿这个的下一集给我。」</p>"
        "<p>「你自己拿啦。」</p>"
    )
    extra_body = "<p>这是好中文版独有的特典一。</p><p>特典正文二。</p><p>特典正文三。</p><p>特典正文四。</p><p>特典正文五。</p>"
    _make_mini_epub(base_ep, [("ch1.xhtml", zh_body), ("extra1.xhtml", extra_body)])

    bi_body = (
        '<p style="opacity:0.4;"><span class="koboSpan" id="k1">別に、</span><ruby><span class="koboSpan" id="k2">仙台</span><rt>せんだい</rt></ruby><span class="koboSpan" id="k3">さんでなければならない理由はない。</span></p>'
        "<p>烂机翻第一句。</p>"
        '<p style="opacity:0.4;"><span class="koboSpan" id="k4">週に一回、三時間。</span></p>'
        "<p>烂机翻第二句。</p>"
        '<p style="opacity:0.4;"><span class="koboSpan" id="k5">五千円を払う。</span></p>'
        "<p>烂机翻第三句。</p>"
        '<p style="opacity:0.4;"><span class="koboSpan" id="k6">「宮城、これの次の巻を取って」</span></p>'
        "<p>烂机翻第四句。</p>"
        '<p style="opacity:0.4;"><span class="koboSpan" id="k7">「自分で取ってよ」</span></p>'
        "<p>烂机翻第五句。</p>"
    )
    _make_mini_epub(sec_ep, [("p1.xhtml", bi_body)])

    res = merge(
        str(base_ep),
        str(sec_ep),
        str(out_ep),
        Options(mode="embed", order="secondary-first", extract_filter="auto"),
    )
    assert not res.errors
    assert res.report["summary"]["paragraphs_embedded"] == 5

    out = Epub.read(out_ep)
    assert not validate(out)
    ch1_txt = out.files["OEBPS/text/ch1.xhtml"].decode("utf-8")
    css_txt = out.files["OEBPS/bilingual-studio.css"].decode("utf-8")
    # Preserves ruby, filters out bad Chinese, strips koboSpan/inline opacity, puts JA before ZH, applies opacity: 0.4 CSS
    assert "<ruby>仙台<rt>せんだい</rt></ruby>" in ch1_txt
    assert "烂机翻" not in ch1_txt
    assert "koboSpan" not in ch1_txt
    assert "opacity:0.4" not in ch1_txt
    assert 'class="bt-src"' in ch1_txt
    assert 'class="bt-trans"' in ch1_txt
    assert "opacity: 0.4;" in css_txt
    assert ch1_txt.index("週に一回、三時間。") < ch1_txt.index("一周一次，每次三小时。")
    # Extra chapter in Base is preserved untouched
    assert "这是好中文版独有的特典一。" in out.files["OEBPS/text/extra1.xhtml"].decode("utf-8")


def test_embed_mode_details_fold(tmp_path: Path):
    base_ep = tmp_path / "good_zh.epub"
    sec_ep = tmp_path / "source_ja.epub"
    out_ep = tmp_path / "out_fold.epub"

    zh_body = (
        "<p>其实也没有非要仙台同学不可的理由。</p>"
        "<p>一周一次，每次三小时。</p>"
        "<p>我会付给她五千圆。</p>"
        "<p>「宫城，拿这个的下一集给我。」</p>"
        "<p>「你自己拿啦。」</p>"
    )
    extra_body = "<p>特典一。</p><p>特典二。</p><p>特典三。</p><p>特典四。</p><p>特典五。</p>"
    _make_mini_epub(base_ep, [("ch1.xhtml", zh_body), ("extra1.xhtml", extra_body)])

    ja_body = (
        '<p>別に、<ruby>仙台<rt>せんだい</rt></ruby>さんでなければならない理由はない。</p>'
        "<p>週に一回、三時間。</p>"
        "<p>五千円を払う。</p>"
        "<p>「宮城、これの次の巻を取って」</p>"
        "<p>「自分で取ってよ」</p>"
    )
    _make_mini_epub(sec_ep, [("p1.xhtml", ja_body)])

    res = merge(
        str(base_ep),
        str(sec_ep),
        str(out_ep),
        Options(mode="embed", order="secondary-first", fold_translation=True, fold_label="查看译文"),
    )
    assert not res.errors
    assert res.report["summary"]["paragraphs_embedded"] == 5

    out = Epub.read(out_ep)
    assert not validate(out)
    ch1_txt = out.files["OEBPS/text/ch1.xhtml"].decode("utf-8")
    css_txt = out.files["OEBPS/bilingual-studio.css"].decode("utf-8")
    assert 'class="bt-src bt-src-primary"' in ch1_txt
    assert '<details class="bt-fold"><summary class="bt-fold-summary">查看译文</summary><p class="bt-trans">' in ch1_txt
    assert "<ruby>仙台<rt>せんだい</rt></ruby>" in ch1_txt
    assert "details.bt-fold" in css_txt
    # Extra chapter without original counterpart must NOT be folded
    extra_txt = out.files["OEBPS/text/extra1.xhtml"].decode("utf-8")
    assert "<details" not in extra_txt and "特典一。" in extra_txt


def test_embed_mode_popup_footnote(tmp_path: Path):
    base_ep = tmp_path / "good_zh.epub"
    sec_ep = tmp_path / "source_ja.epub"
    out_ep = tmp_path / "out_popup.epub"

    zh_body = (
        "<p>其实也没有非要仙台同学不可的理由。</p>"
        "<p>一周一次，每次三小时。</p>"
        "<p>我会付给她五千圆。</p>"
        "<p>「宫城，拿这个的下一集给我。」</p>"
        "<p>「你自己拿啦。」</p>"
    )
    extra_body = "<p>特典一。</p><p>特典二。</p><p>特典三。</p><p>特典四。</p><p>特典五。</p>"
    _make_mini_epub(base_ep, [("ch1.xhtml", zh_body), ("extra1.xhtml", extra_body)])

    ja_body = (
        '<p>別に、<ruby>仙台<rt>せんだい</rt></ruby>さんでなければならない理由はない。</p>'
        "<p>週に一回、三時間。</p>"
        "<p>五千円を払う。</p>"
        "<p>「宮城、これの次の巻を取って」</p>"
        "<p>「自分で取ってよ」</p>"
    )
    _make_mini_epub(sec_ep, [("p1.xhtml", ja_body)])

    res = merge(
        str(base_ep),
        str(sec_ep),
        str(out_ep),
        Options(mode="embed", order="secondary-first", display="popup"),
    )
    assert not res.errors
    assert res.report["summary"]["paragraphs_embedded"] == 5

    out = Epub.read(out_ep)
    assert not validate(out)
    ch1_txt = out.files["OEBPS/text/ch1.xhtml"].decode("utf-8")
    assert 'epub:type="noteref"' in ch1_txt
    assert 'href="#bt-fn-1"' in ch1_txt
    assert 'epub:type="footnote"' in ch1_txt
    assert 'id="bt-fn-1"' in ch1_txt
    assert "<ruby>仙台<rt>せんだい</rt></ruby>" in ch1_txt
    assert 'class="bt-src bt-src-primary"' in ch1_txt
    # Extra chapter without original counterpart stays untouched
    extra_txt = out.files["OEBPS/text/extra1.xhtml"].decode("utf-8")
    assert "noteref" not in extra_txt and "特典一。" in extra_txt


def test_cross_lingual_3to1_merge():
    cn = [
        "「你在干嘛？」",
        "他并没有想要和她扯上关系之类的动机。",
        "可是，把露出那种表情的人放着不管，总觉得良心过不去。",
        "只是这样而已。",
        "「谢谢你。」",
    ]
    en = [
        '"What are you doing?"',
        "He wasn't really looking to make any kind of connection with her. Still, leaving someone with that expression on her face didn't sit right with his conscience. That was all it was.",
        '"Thank you."',
    ]
    pairs = align_multilingual(cn, en, mode="cross")
    mapping = {tuple(p.a): tuple(p.b) for p in pairs if p.a and p.b}
    assert mapping[(0,)] == (0,)
    assert mapping[(1, 2, 3)] == (1,)
    assert mapping[(4,)] == (2,)
