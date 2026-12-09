"""Fault-tolerant XHTML reading and strict, normalised XHTML writing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

XHTML_NS = "http://www.w3.org/1999/xhtml"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"

# Elements that must be written as <x/> (void). Everything else in the XHTML
# namespace is written as <x></x> when empty, because self-closed <script/>,
# <a/>, <p/> ... are misparsed by several reading systems.
VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}

_STRICT = dict(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=True)

_RE_CLOSE_BR = re.compile(rb"</br\s*>", re.I)
_RE_OPEN_BR = re.compile(rb"<br((?:\s[^<>]*?)?)(?<!/)>", re.I)
_RE_NBSP = re.compile(rb"&nbsp;")
_RE_BAD_AMP = re.compile(rb"&(?!(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);)")
_HTML_ENTITIES = {  # entities legal in HTML but not in XML
    rb"&nbsp;": b"&#160;", rb"&copy;": b"&#169;", rb"&hellip;": b"&#8230;",
    rb"&mdash;": b"&#8212;", rb"&ndash;": b"&#8211;",
}


@dataclass
class ParseResult:
    root: etree._Element
    notes: list[str] = field(default_factory=list)


def _strict_parse(data: bytes) -> etree._Element:
    return etree.fromstring(data, etree.XMLParser(**_STRICT))


def _repair_bytes(data: bytes) -> tuple[bytes, list[str]]:
    notes: list[str] = []
    fixed = data
    n = len(_RE_CLOSE_BR.findall(fixed))
    if n:
        fixed = _RE_CLOSE_BR.sub(b"", fixed)
        notes.append(f"removed {n} stray </br>")
    n = len(_RE_OPEN_BR.findall(fixed))
    if n:
        fixed = _RE_OPEN_BR.sub(rb"<br\1/>", fixed)
        notes.append(f"self-closed {n} unclosed <br>")
    for ent, rep in _HTML_ENTITIES.items():
        if ent in fixed:
            fixed = fixed.replace(ent, rep)
            notes.append(f"replaced HTML entity {ent.decode()}")
    if _RE_BAD_AMP.search(fixed):
        fixed = _RE_BAD_AMP.sub(b"&amp;", fixed)
        notes.append("escaped bare '&'")
    return fixed, notes


def parse_xhtml(data: bytes) -> ParseResult:
    """Parse as strictly as possible, repairing known breakage; never raise on bad markup."""
    try:
        return ParseResult(_strict_parse(data))
    except etree.XMLSyntaxError:
        pass
    fixed, notes = _repair_bytes(data)
    try:
        return ParseResult(_strict_parse(fixed), notes)
    except etree.XMLSyntaxError:
        pass
    parser = etree.XMLParser(recover=True, **_STRICT)
    root = etree.fromstring(fixed, parser)
    if root is None:
        raise ValueError("unrecoverable XHTML")
    notes.append("used lxml recover mode (some markup was dropped)")
    return ParseResult(root, notes)


def _normalise_empty(root: etree._Element) -> None:
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.tag.startswith("{" + XHTML_NS + "}"):
            local = el.tag.rsplit("}", 1)[1]
            if local not in VOID and len(el) == 0 and el.text is None:
                el.text = ""  # forces <x></x>


def serialize_xhtml(root: etree._Element) -> bytes:
    _normalise_empty(root)
    body = etree.tostring(root, encoding="utf-8", xml_declaration=False)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n' + body + b"\n"


def strict_check(data: bytes) -> str | None:
    """Return None if `data` is well-formed XML, else the error message."""
    try:
        _strict_parse(data)
        return None
    except etree.XMLSyntaxError as e:
        return str(e)
