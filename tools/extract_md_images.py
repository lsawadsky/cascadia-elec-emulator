"""Split a Google-Docs-exported markdown file into text + image files.

Usage: python3 -I extract_md_images.py <input.md> <out_dir>
Writes <out_dir>/<stem>.md with inline base64 images replaced by relative file links,
and <out_dir>/images/<stem>_NN.<ext>.
"""
import base64, re, sys, pathlib

src = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2])
img_dir = out / "images"; img_dir.mkdir(parents=True, exist_ok=True)
text = src.read_text(encoding="utf-8")
stem = re.sub(r"[^A-Za-z0-9]+", "_", src.stem).strip("_")
n = 0
refs = {}

def save(mime, data):
    global n
    n += 1
    ext = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "gif": "gif", "webp": "webp", "svg+xml": "svg"}.get(mime, "bin")
    name = f"{stem}_{n:02d}.{ext}"
    (img_dir / name).write_bytes(base64.b64decode(data))
    return f"images/{name}"

# Reference-style definitions:  [image1]: <data:image/png;base64,....>
def defn(m):
    refs[m.group(1)] = save(m.group(2), m.group(3))
    return f"[{m.group(1)}]: {refs[m.group(1)]}"
text = re.sub(r"^\[([^\]]+)\]:\s*<?data:image/([a-z+]+);base64,([A-Za-z0-9+/=]+)>?", defn, text, flags=re.M)
# Inline: ![alt](data:image/png;base64,...)
text = re.sub(r"\(data:image/([a-z+]+);base64,([A-Za-z0-9+/=]+)\)", lambda m: f"({save(m.group(1), m.group(2))})", text)
(out / f"{stem}.md").write_text(text, encoding="utf-8")
print(f"{src.name}: {n} images -> {out}")
