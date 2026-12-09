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

    m = sub.add_parser("merge", help="merge two EPUBs (swap mode or flexible-base embed mode)")
    m.add_argument("bilingual", help="base EPUB (bilingual EPUB in swap mode; chosen Base EPUB in embed mode)")
    m.add_argument("chinese", help="secondary EPUB (good translation in swap mode; injected EPUB in embed mode)")
    m.add_argument("-o", "--output", help="output EPUB path")
    m.add_argument("--mode", choices=["swap", "embed"], default="swap",
                   help="swap: replace ZH in bilingual base (default); embed: inject aligned paragraphs into chosen Base EPUB")
    m.add_argument("--lang-pair", choices=["auto", "ja-zh", "en-zh", "en-fr", "zh-zh", "cross"], default="auto",
                   help="language pair for alignment in embed mode (default auto)")
    m.add_argument("--order", choices=["secondary-first", "base-first"], default="secondary-first",
                   help="paragraph order in embed mode: secondary-first (original above base, default) or base-first")
    m.add_argument("--extract-filter", default="auto",
                   help="filter secondary EPUB paragraphs: auto|all|ja|zh|en|opacity|kobo|css:<pattern> (default auto)")
    m.add_argument("--display", choices=["parallel", "popup", "details"], default="parallel",
                   help="translation display mode: parallel (default), popup (EPUB3 noteref+footnote for Koodo/Apple Books), or details (<details> fold)")
    m.add_argument("--fold-translation", action="store_true",
                   help="shorthand for --display details")
    m.add_argument("--fold-label", default="",
                   help="custom label for popup badge (default: 译) or details summary (default: 译文)")
    m.add_argument("--report", help="write alignment report JSON here")
    m.add_argument("--names", help="names.csv: surface,romaji overrides")
    m.add_argument("--ruby", choices=["none", "romaji", "hiragana"], default="none",
                   help="extra ruby added over kanji (default none; original ruby is always kept)")
    m.add_argument("--no-extras", action="store_true", help="do not append ZH-only extra chapters (swap mode)")
    m.add_argument("--min-sim", type=float, default=0.25, help="below this a pair is not replaced/embedded")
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
    eff_display = args.display if args.display != "parallel" else ("details" if args.fold_translation else "parallel")
    res = merge(
        args.bilingual,
        args.chinese,
        args.output,
        Options(
            mode=args.mode,
            lang_pair=args.lang_pair,
            order=args.order,
            extract_filter=args.extract_filter,
            display=eff_display,
            fold_translation=args.fold_translation,
            fold_label=args.fold_label,
            ruby=args.ruby,
            extras=not args.no_extras,
            min_sim=args.min_sim,
            names_path=args.names,
        ),
        dry_run=args.dry_run,
    )
    if args.report:
        Path(args.report).write_text(json.dumps(res.report, ensure_ascii=False, indent=2), encoding="utf-8")
    s = res.report.get("summary", {})
    action = "embedded" if args.mode == "embed" else "replaced"
    disp_tag = f"+{eff_display}" if eff_display != "parallel" else ""
    print(f"[{args.mode}{disp_tag}] {action} {s.get('paragraphs_replaced', 0)} paragraphs, {s.get('flagged', 0)} flagged; "
          f"extra ruby ({args.ruby}): {res.report.get('romaji', {}).get('ruby_added', 0)}; "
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
