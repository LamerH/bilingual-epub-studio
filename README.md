# Bilingual EPUB Studio

A zero-server **Web App** (GitHub Pages ready, 100% client-side) + **Python CLI** for creating clean bilingual EPUBs across any language pair.

## Features

- **Flexible Base EPUB (`embed` mode)**: Merge any two EPUBs (e.g. JA + ZH, EN + ZH, EN + FR) and freely choose which book is the **Base** — preserving its layout, illustrations, CSS, TOC, and extra chapters.
- **Bilingual Core Swap (`swap` mode)**: Keep the original language and illustrations of an existing bilingual EPUB, replace its translation with a better one, and append extra chapters.
- **Smart Noise Filtering**: When extracting source text from an existing bilingual EPUB (such as Kobo/plugin-generated books with `koboSpan` or `opacity:0.4`), automatically filters out the old translation while preserving original `<ruby>` / `<rt>` furigana.
- **Original-First Order & Dual-Tone Visual Hierarchy**: Places the original language above the translation by default (configurable), styling original paragraphs with `opacity: 0.4` (matching the soft muted tone of the bilingual base book) and translation paragraphs at full contrast.
- **3 Translation Display Modes (Study-Friendly)**:
  - `parallel` (default): clean top/bottom bilingual layout (`opacity: 0.4` original + crisp translation).
  - `popup`: **EPUB3 Pop-up Footnotes** (`<a epub:type="noteref">` + `<aside epub:type="footnote">`) — natively supported by **Koodo Reader** and **Apple Books**; tap the inline `译` badge to open a floating translation popup without reflowing pagination.
  - `details`: native HTML5 `<details><summary>译文</summary><p>...</p></details>` inline fold (zero JS) for readers/browsers that support collapsible `<details>`.
- **Visual Review Workbench (Web App)**: Side-by-side chapter-grouped review panel for all flagged low-similarity / non-1:1 pairs — confirm, re-select from neighboring paragraphs (`±6`), or skip before exporting the final EPUB.
- **Strict XHTML Repair & Validation**: Repairs malformed tags (such as stray `</br>`, unclosed `<br>`, HTML entities) and runs strict XML validation on every output file.

## Web App (GitHub Pages)

The pure-ES-module, zero-build web app lives in [`docs/`](docs/):

1. Enable **GitHub Pages** on your repository (`Settings -> Pages -> Source: Deploy from a branch -> /docs`).
2. Or preview locally:
   ```powershell
   python -m http.server 8000 -d docs
   ```
   Then open `http://localhost:8000` in your browser. All EPUB processing happens locally in the browser; no files are uploaded.

## Python CLI

```powershell
uv sync

# 1. Flexible Base Embed mode (e.g. Good ZH as Base, JA extracted from bilingual/monolingual source)
uv run epub-merge merge good_zh.epub source_ja.epub -o bilingual.epub --mode embed --report report.json

# 1b. Embed mode with EPUB3 Pop-up translations (Koodo Reader / Apple Books)
uv run epub-merge merge good_zh.epub source_ja.epub -o bilingual_popup.epub --mode embed --display popup

# 1c. Embed mode with collapsible <details> translations
uv run epub-merge merge good_zh.epub source_ja.epub -o bilingual_fold.epub --mode embed --display details --fold-label "译文"

# 2. Bilingual Swap mode (replace old ZH in a bilingual EPUB and append extras)
uv run epub-merge merge bilingual.epub good_zh.epub -o merged.epub --mode swap --report report.json

# 3. Strict XML validation
uv run epub-merge validate bilingual.epub
```

Key options:
- `--mode swap|embed` (default `swap`)
- `--lang-pair auto|ja-zh|en-zh|en-fr|zh-zh|cross` (default `auto`)
- `--order secondary-first|base-first` (default `secondary-first`, original above base)
- `--extract-filter auto|all|ja|zh|en|opacity|kobo|css:<pattern>` (default `auto`)
- `--display parallel|popup|details` (default `parallel`) and `--fold-label` (custom badge/summary label; default `译` for `popup`, `译文` for `details`)
- `--ruby none|romaji|hiragana` (default `none`; original `<ruby>` is always preserved)
- `--names names.csv`, `--no-extras`, `--min-sim`, `--dry-run`

## Copyright

Never commit books. `.gitignore` blocks `*.epub`, `*.zip`, `local_samples/` and unpacked trees.
