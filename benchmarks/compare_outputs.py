"""Compare de-identified outputs of the same Data_Root word by word.

Usage: python benchmarks/compare_outputs.py <Data_Root> <out.jsonl> LABEL=<Data_Deidentified> [LABEL=<dir> ...] [--limit N]
For every text-layer word of each source page, decides per output whether it is still visible or masked
(pixels), tags the word (NAME from folder, PHONE, BHYT, TIME, GENDER, OTHER), and writes one JSON line per file.
Scan pages (images, no words) get the changed pixel share per output. Values stay local (patient data)."""

import json, re, sys, unicodedata
from pathlib import Path
import fitz

DPI = 100
PH = re.compile(r'^(?:\+84|0)\d{9}$|^0\d{3}[ .]\d{3}[ .]\d{3}$')
BH = re.compile(r'^[A-Z]{2}\d{13}$')
TIME = re.compile(r'^\d{1,2}[:h]\d{2}(?::\d{2})?$')


def fold(s):
    s = unicodedata.normalize('NFD', s.replace('Đ', 'D').replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]', '', ''.join(c for c in s if unicodedata.category(c) != 'Mn').lower())


DARK = bytes(1 if v < 128 else 0 for v in range(256))


def gray(page, size):
    """Output page rendered to exactly the source pixmap size (None if impossible)."""
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
    if (pix.width, pix.height) != size:
        r = page.rect
        pix = page.get_pixmap(matrix=fitz.Matrix(size[0] / r.width, size[1] / r.height), colorspace=fitz.csGRAY)
    return pix if (pix.width, pix.height) == size else None


def binary(src, out):
    """Dark-pixel maps of source, output and both (bytes of 0/1)."""
    s, o = src.samples.translate(DARK), out.samples.translate(DARK)
    both = (int.from_bytes(s, 'big') & int.from_bytes(o, 'big')).to_bytes(len(s), 'big')
    return s, o, both


def state(maps, w, h, r):
    """'shown' or 'masked' for word box r (pixel coords)."""
    s, o, both = maps
    x0, y0, x1, y1 = max(0, int(r.x0)), max(0, int(r.y0)), min(w, int(r.x1) + 1), min(h, int(r.y1) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    ink = kept = dark_o = 0
    for y in range(y0, y1):
        a, b = y * w + x0, y * w + x1
        ink += s.count(1, a, b)
        kept += both.count(1, a, b)
        dark_o += o.count(1, a, b)
    n = (x1 - x0) * (y1 - y0)
    if not ink:
        return None
    if dark_o > 0.85 * n and ink < 0.6 * n:  # filled black box
        return 'masked'
    return 'shown' if kept >= 0.5 * ink else 'masked'


def changed_share(src, out):
    s, o = src.samples, out.samples
    if len(s) != len(o):
        return None
    step = 7
    return round(sum(abs(s[i] - o[i]) > 60 for i in range(0, len(s), step)) / (len(s) / step), 4)


def main():
    root = Path(sys.argv[1])
    dest = open(sys.argv[2], 'w', encoding='utf8')
    outs = [a.split('=', 1) for a in sys.argv[3:] if '=' in a]
    limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else None
    for i, sp in enumerate(sorted(p for p in root.rglob('*') if p.is_file() and p.suffix.lower() == '.pdf')[:limit]):
        rel = sp.relative_to(root)
        toks = {fold(t) for t in sp.parent.name.split('_', 1)[-1].split('_') if len(fold(t)) >= 2}
        rec = dict(i=i, rel=str(rel), missing=[], pages=[])
        docs = {}
        for label, d in outs:
            p = Path(d) / rel
            if p.is_file():
                docs[label] = fitz.open(p)
            else:
                rec['missing'].append(label)
        with fitz.open(sp) as src:
            for pn, page in enumerate(src):
                spx = page.get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
                opx, maps = {}, {}
                for label, doc in docs.items():
                    if pn < len(doc):
                        pix = gray(doc[pn], (spx.width, spx.height))
                        if pix:
                            opx[label] = pix
                            maps[label] = binary(spx, pix)
                words = page.get_text('words')
                prec = dict(n=pn + 1, words=len(words))
                if len(words) < 10 and page.get_images():
                    prec['scan_changed'] = {k: changed_share(spx, v) for k, v in opx.items()}
                folded = [fold(w[4]) for w in words]
                tagged = []
                for k, w in enumerate(words):
                    t = w[4]
                    nb = (k > 0 and folded[k - 1] in toks) or (k + 1 < len(words) and folded[k + 1] in toks)
                    # A label ("Tuổi:") folds like a name token ("TƯƠI") but is not part of the name.
                    tag = (
                        'NAME'
                        if folded[k] in toks and nb and not t.endswith(':')
                        else 'PHONE'
                        if PH.match(t)
                        else 'BHYT'
                        if BH.match(t)
                        else 'TIME'
                        if TIME.match(t)
                        else 'GENDER'
                        if t in ('Nam', 'Nữ')
                        else 'OTHER'
                    )
                    r = fitz.Rect(w[:4]) * page.rotation_matrix * fitz.Matrix(DPI / 72, DPI / 72)
                    st = {k2: state(m, spx.width, spx.height, r) for k2, m in maps.items()}
                    tagged.append([t, tag, w[5], w[6], st])
                prec['w'] = tagged
                rec['pages'].append(prec)
        for d in docs.values():
            d.close()
        dest.write(json.dumps(rec, ensure_ascii=False) + '\n')
        dest.flush()
        print(i, flush=True)  # no folder name: it carries the patient's name


if __name__ == '__main__':
    main()
