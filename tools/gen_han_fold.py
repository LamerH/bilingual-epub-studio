"""Generate han_fold.json: maps traditional / Japanese-shinjitai Han chars to simplified Chinese (char level)."""
import json, pathlib, opencc
d = pathlib.Path(opencc.__file__).parent / "dictionary"
fold = {}
for line in (d / "TSCharacters.txt").read_text(encoding="utf8").splitlines():
    p = line.split("\t")
    if len(p) == 2 and p[0] != p[1].split()[0]:
        fold[p[0]] = p[1].split()[0]
for line in (d / "JPVariants.txt").read_text(encoding="utf8").splitlines():
    p = line.split("\t")
    if len(p) == 2:
        trad = p[0]; jp = p[1].split()[0]
        simp = fold.get(trad, trad)
        if jp != simp:
            fold.setdefault(jp, simp)
# traditional variants used in older zh text that TSCharacters keeps (pre-existing _VARIANTS table)
for k, v in {"圆": "元", "姊": "姐", "著": "着", "裡": "里", "裏": "里", "裡": "里"}.items():
    fold[k] = v
out = pathlib.Path(__file__).resolve().parent.parent / "src" / "bilingual_epub_studio" / "han_fold.json"
out.write_text(json.dumps(fold, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
print(len(fold), out)
