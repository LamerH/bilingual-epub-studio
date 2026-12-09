"""Minimal EPUB container read / write / validate (zip level)."""

from __future__ import annotations

import posixpath
import zipfile
from pathlib import Path

from lxml import etree

from .xmlfix import strict_check

XML_LIKE = (".xhtml", ".html", ".htm", ".opf", ".ncx", ".xml", ".svg")


class Epub:
    def __init__(self, files: dict[str, bytes]):
        self.files = files  # insertion order is preserved

    @classmethod
    def read(cls, path: str | Path) -> "Epub":
        with zipfile.ZipFile(path) as z:
            return cls({i.filename: z.read(i) for i in z.infolist() if not i.is_dir()})

    def write(self, path: str | Path) -> None:
        names = list(self.files)
        if "mimetype" in names:  # must be first and stored uncompressed
            names.remove("mimetype")
            names.insert(0, "mimetype")
        with zipfile.ZipFile(path, "w") as z:
            for n in names:
                comp = zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED
                z.writestr(zipfile.ZipInfo(n, date_time=(2000, 1, 1, 0, 0, 0)), self.files[n], comp)

    # -- package helpers -------------------------------------------------
    @property
    def opf_path(self) -> str:
        root = etree.fromstring(self.files["META-INF/container.xml"])
        el = root.find(".//{*}rootfile")
        return el.get("full-path")

    def opf(self) -> etree._Element:
        return etree.fromstring(self.files[self.opf_path])

    def spine_paths(self) -> list[str]:
        opf = self.opf()
        base = posixpath.dirname(self.opf_path)
        manifest = {i.get("id"): i.get("href") for i in opf.iterfind(".//{*}manifest/{*}item")}
        out = []
        for ref in opf.iterfind(".//{*}spine/{*}itemref"):
            href = manifest.get(ref.get("idref"))
            if href:
                out.append(posixpath.normpath(posixpath.join(base, href)))
        return out


def validate(epub: Epub) -> list[tuple[str, str]]:
    """Strict XML check of every XML-like file. Returns [(path, error)]; empty means clean."""
    errors = []
    for name, data in epub.files.items():
        if name.lower().endswith(XML_LIKE):
            err = strict_check(data)
            if err:
                errors.append((name, err))
    return errors
