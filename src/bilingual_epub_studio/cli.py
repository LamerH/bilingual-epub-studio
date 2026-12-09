"""Command line interface."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .epubio import Epub, validate
from .merge import Options, merge


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="epub-merge", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("merge", help="merge a bilingual EPUB with a better Chinese-only EPUB")
    m.add_argument("bilingual", help="bilingual JA/ZH EPUB (base book: Japanese + images are kept)")
    m.add_argument("chinese", help="Chinese-only EPUB (good translation)")
    m.add_argument("-o", "--output", help="output EPUB path")
    m.add_argument("--report", help="write alignment report JSON here")
    m.add_argument("--names", help="names.csv: surface,romaji overrides")
    m.add_argument("--no-romaji", action="store_true")
    m.add_argument("--no-extras", action="store_true", help="do not append ZH-only extra chapters")
    m.add_argument("--min-sim", type=float, default=0.25, help="below this a pair is not replaced")
    m.add_argument("--dry-run", action="store_true", help="align and report only; write no EPUB")
    m.add_argument("-v", "--verbose", action="store_true")

    v = sub.add_parser("validate", help="strict XML check of every XHTML/OPF/NCX in an EPUB")
    v.add_argument("epub")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if getattr(args, "verbose", False) else logging.WARNING,
                        format="%(message)s")
    if args.cmd == "validate":
        errs = validate(Epub.read(args.epub))
        for f, e in errs:
            print(f"ERROR {f}: {e}")
        print("OK: all XML files are well-formed" if not errs else f"{len(errs)} file(s) invalid")
        return 1 if errs else 0

    if not args.output and not args.dry_run:
        ap.error("-o/--output is required unless --dry-run")
    res = merge(args.bilingual, args.chinese, args.output,
                Options(romaji=not args.no_romaji, extras=not args.no_extras, min_sim=args.min_sim,
                        names_path=args.names), dry_run=args.dry_run)
    if args.report:
        Path(args.report).write_text(json.dumps(res.report, ensure_ascii=False, indent=2), encoding="utf-8")
    s = res.report.get("summary", {})
    print(f"replaced {s.get('paragraphs_replaced', 0)} paragraphs, {s.get('flagged', 0)} flagged; "
          f"romaji ruby: {res.report.get('romaji', {}).get('ruby_added', 0)}; "
          f"extras: {len(res.report.get('extras', []))}")
    for f in res.report.get("normalised_files", []):
        print(f"  repaired {f['file']}: {'; '.join(f['fixes'])}")
    if res.errors:
        for f, e in res.errors:
            print(f"XML ERROR {f}: {e}")
        return 2
    print("strict XML validation: 0 errors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
