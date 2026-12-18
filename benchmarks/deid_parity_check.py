"""Check a workspace's exported PDFs against the /deid rules: is there still ink where a rule would mask?

Pairs Data_Root/<folder>/<file>.pdf with Data_Deidentified/<folder>/<file>.pdf. Read-only; never prints page text.
"""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fitz
from hmu.batch import worker as batch_worker
from hmu.detect import page_rules


def _has_ink(page, rect) -> bool:
    # 1pt inset: glyphs touching a mask bleed into its edge pixels when 200 dpi output is rendered at 150 dpi.
    inner = fitz.Rect(rect) + (1, 1, -1, -1)
    pix = page.get_pixmap(dpi=150, clip=rect if inner.is_empty else inner, colorspace=fitz.csGRAY, alpha=False)
    return min(pix.samples, default=255) < 250


def _scan(workspace: Path):
    """(rects that still hold ink, what was and was not checked)."""
    source_root, output_root = workspace / 'Data_Root', workspace / 'Data_Deidentified'
    found, totals, values = [], Counter(), {}
    folders = {}
    for src in sorted(source_root.rglob('*.pdf')):
        rel = src.relative_to(source_root)
        out = output_root / rel
        number = folders.setdefault(src.parent, len(folders) + 1)  # position among Data_Root folders holding PDFs
        if len(rel.parts) != 2 or not out.is_file():
            totals['unchecked'] += 1
            continue
        if src.parent not in values:  # the worker's own folder condition, read once per folder
            values[src.parent] = batch_worker.folder_deid_values({'source_path': str(src)})
        with fitz.open(src) as source, fitz.open(out) as output:
            if source.page_count != output.page_count:
                totals['unchecked'] += 1
                continue
            totals['files'] += 1
            for pn, (page, exported) in enumerate(zip(source, output), 1):
                totals['rotated'] += bool(page.rotation)
                for q in page_rules.page_proposals(page, values[src.parent]):
                    found += [
                        dict(file=rel.as_posix(), folder_number=number, page=pn, kind=q['kind'], rule=q['rule'])
                        for rect in q['rects']
                        if _has_ink(exported, rect)
                    ]
    totals['copies'] = sum(p.is_dir() and bool(re.search(r'_Copy\d+$', p.name)) for p in output_root.glob('*'))
    return found, totals


def check(workspace: Path) -> list[dict]:
    """One dict(file, page, kind, rule) per rule rect that still has ink in the exported PDF."""
    return _scan(Path(workspace))[0]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    found, totals = _scan(parser.parse_args(argv).workspace)
    print(
        f"Đã so {totals['files']} file; chưa kiểm: {totals['unchecked']} "
        '(không có bản xuất cùng đường dẫn, khác số trang, hoặc không nằm trong Data_Root/<folder>/).'
    )
    print(f"Trang xoay (nên xem lại bằng mắt): {totals['rotated']}")
    if totals['copies']:
        print(f"Thư mục _CopyN: {totals['copies']} (bản xuất lại nằm ở đó KHÔNG được kiểm)")
    print(f'Vùng còn mực: {len(found)}')
    for kind, count in sorted(Counter(r['kind'] for r in found).items()):
        print(f'  {kind}: {count}')
    # Folder names hold the patient's ID and name, so only their position in Data_Root is printed.
    for folder, name, page, kind in sorted(
        {(r['folder_number'], Path(r['file']).name, r['page'], r['kind']) for r in found}
    ):
        print(f'  [folder {folder}] {name} trang {page}: {kind}')
    # A run that skipped something is not a pass.
    return int(bool(found or totals['unchecked'] or totals['copies'] or not totals['files']))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
