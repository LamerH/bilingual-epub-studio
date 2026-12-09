# Bilingual EPUB Studio

Merge a bilingual (JA/ZH) EPUB with a better Chinese-only translation:

- keeps the Japanese text, illustrations, CSS and layout of the bilingual book;
- adds Hepburn romaji (with macrons ā ī ū ē ō) as `<ruby>` over Japanese kanji (existing ruby is kept);
- replaces the Chinese lines with the good translation (paragraph-level alignment);
- appends Chinese-only extra chapters that the bilingual book lacks;
- normalises every `.xhtml` (e.g. stray `<br>` / `</br>`) and strictly validates the result.

## Usage

```powershell
uv sync
uv run epub-merge merge bilingual.epub chinese.epub -o merged.epub --report merged.report.json -v
uv run epub-merge validate merged.epub
```

Options: `--names names.csv` (copy `names.example.csv`), `--no-romaji`, `--no-extras`, `--min-sim`, `--dry-run`.

## Copyright

Never commit books. `.gitignore` blocks `*.epub`, `*.zip`, `local_samples/` and unpacked trees.
