"""Apply an approved review to a page: remove selected image paints and burn in the masks."""

import collections
import re
import math
import copy

import fitz
from pypdf.generic import ContentStream, DecodedStreamObject

from hmu.jobs.store import ReviewError, validate_redaction_regions
from hmu.pdf.watermark import _watermark_proof, _watermark_xrefs


def _graphics_image_spans(page, source, selected_rects, infos, names):
    # shortcut: only unquoted graphics streams; text, comments and inline images use pypdf.
    if any(marker in source for marker in (b'(', b'<', b'%', b'BI')):
        return None
    number = rb'[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)'
    allowed = set(
        b'b b* B B* BDC BMC BT BX c CS cs d d0 d1 DP EMC ET EX f F f* G g gs h i j J K k l m M MP n re RG rg ri s S SC sc SCN scn sh T* Tc Td TD Tf Tj TJ TL Tm Tr Ts Tw Tz v w W W* y'.split()
    )
    # Consume complete PDF names and regular tokens, never operator suffixes inside a name.
    boundary = rb'(?=[\x00\t\n\f\r ()<>\[\]/%]|$)'
    inert = (
        rb'(?:(?:'
        + number
        + rb'|'
        + b'|'.join(re.escape(op) for op in sorted(allowed, key=len, reverse=True))
        + rb')'
        + boundary
        + rb'[\x00\t\n\f\r ]*)+'
    )
    # Skip validated vector operands/operators in C; retain original byte offsets for image paints.
    tokens = re.compile(
        rb'(?P<inert>'
        + inert
        + rb')|(?P<space>[\x00\t\n\f\r ]+)|/[^\x00\t\n\f\r ()<>\[\]/%]*|[^\x00\t\n\f\r ()<>\[\]/%]+|[\[\]]'
    )
    ctm = fitz.Matrix(1, 0, 0, 1, 0, 0)
    stack = []
    spans = []
    previous = None
    depth = 0
    for match in tokens.finditer(source):
        if match.lastgroup == 'space':
            continue
        if match.lastgroup == 'inert':
            previous = None
            continue
        value = match.group()
        if value == b'[':
            depth += 1
            previous = None
            continue
        if value == b']':
            depth -= 1
            if depth < 0:
                return None
            previous = None
            continue
        if depth:
            continue
        if value == b'q':
            stack.append(fitz.Matrix(ctm))
        elif value == b'Q':
            if not stack:
                return None
            ctm = stack.pop()
        elif value == b'cm':
            values = source[max(0, match.start() - 512) : match.start()].split()[-6:]
            if len(values) != 6 or not all(re.fullmatch(number, v) for v in values):
                return None
            values = list(map(float, values))
            if not all(math.isfinite(v) for v in values):
                return None
            ctm = fitz.Matrix(*values) * ctm
        elif value == b'Do':
            if previous is None or not previous[0].startswith(b'/'):
                return None
            name = previous[0][1:].decode('latin1')
            if name in names:
                bbox = fitz.Rect(0, 0, 1, 1) * ctm * page.transformation_matrix
                index = next(
                    (i for i, r in enumerate(selected_rects) if max(abs(a - b) for a, b in zip(bbox, r)) < 0.5), None
                )
                if index is not None:
                    spans.append((previous[1], match.end(), index))
        elif not value.startswith(b'/') and value not in allowed and not re.fullmatch(number, value):
            return None
        previous = (value, match.start())
    expected = collections.Counter(
        next((i for i, r in enumerate(selected_rects) if max(abs(a - b) for a, b in zip(info['bbox'], r)) < 0.5), None)
        for info in infos
    )
    expected.pop(None, None)
    if stack or depth or collections.Counter(i for _, _, i in spans) != expected:
        return None
    return spans


class _LocatedContentStream(ContentStream):
    """Use pypdf's parser, retaining byte ranges so unrelated drawing bytes never change."""

    def _parse_content_stream(self, stream):
        self.operation_ends = []
        ends = self.operation_ends

        class Operations(list):
            def append(self, item):
                super().append(item)
                ends.append(stream.tell())

        self._operations = Operations()
        super()._parse_content_stream(stream)


def remove_selected_image_paints(page, selected_rects):
    if not selected_rects:
        return []
    infos = page.get_image_info()

    def matches(info, rect):
        return max(abs(a - b) for a, b in zip(info['bbox'], rect)) < 0.5

    matched = {i for i, r in enumerate(selected_rects) if any(matches(info, r) for info in infos)}
    if not matched:
        return []

    def confirmed_removed():
        remaining = page.get_image_info()
        return sorted(i for i in matched if not any(matches(info, selected_rects[i]) for info in remaining))

    doc = page.parent
    images = page.get_images(full=True)
    # Delete image operators, never replace them with Forms: a Form clears a pending path.
    original_contents = doc.xref_get_key(page.xref, 'Contents')[1]
    source = b'\n'.join(doc.xref_stream(x) for x in page.get_contents())
    names = {x[7] for x in images if x[9] == 0}
    spans = _graphics_image_spans(page, source, selected_rects, infos, names)
    if spans:
        pieces = []
        last = 0
        for start, end, _ in spans:
            pieces.append(source[last:start])
            last = end
        pieces.append(source[last:])
        replacement = doc.get_new_xref()
        doc.update_object(replacement, '<< >>')
        doc.update_stream(replacement, b''.join(pieces), compress=False)
        page.set_contents(replacement)
        page._image_info = None
        return confirmed_removed()
    stream = DecodedStreamObject()
    stream.set_data(source)
    content = _LocatedContentStream(stream, None)
    ctm = fitz.Matrix(1, 0, 0, 1, 0, 0)
    stack = []
    ops = []
    removed = []
    removed_operations = []
    for operation_index, (operands, operator) in enumerate(content.operations):
        if operator == b'q':
            stack.append(fitz.Matrix(ctm))
        elif operator == b'Q':
            ctm = stack.pop() if stack else fitz.Matrix(1, 0, 0, 1, 0, 0)
        elif operator == b'cm':
            ctm = fitz.Matrix(*[float(x) for x in operands]) * ctm
        image = operator == b'INLINE IMAGE' or (operator == b'Do' and str(operands[0]).lstrip('/') in names)
        if image:
            bbox = fitz.Rect(0, 0, 1, 1) * ctm * page.transformation_matrix
            match = next(
                (i for i, r in enumerate(selected_rects) if max(abs(a - b) for a, b in zip(bbox, r)) < 0.5), None
            )
            if match is not None:
                removed.append(match)
                removed_operations.append(operation_index)
                continue
        ops.append((operands, operator))
    if not removed:
        return []
    before = page.get_text('text', sort=False)
    pieces = []
    last = 0
    for index in removed_operations:
        start = content.operation_ends[index - 1] if index else 0
        pieces.append(source[last:start])
        last = content.operation_ends[index]
    pieces.append(source[last:])
    rewritten = b''.join(pieces)
    newxref = doc.get_new_xref()
    doc.update_object(newxref, '<< >>')
    doc.update_stream(newxref, rewritten, compress=False)
    page.set_contents(newxref)
    page._image_info = None
    if page.get_text('text', sort=False) != before:
        doc.xref_set_key(page.xref, 'Contents', original_contents)
        page._image_info = None
        return []
    return confirmed_removed()


def _proof_fits(page, proof, proposals):
    """A watermark proof computed earlier may stand in for a new one only if it names streams this page still has.

    Stream numbers (xrefs) are those of the file the proof was made on: a proof made on another page, or on a file that
    was rewritten since, names streams this page does not have. What the proposals name must be in the proof too.
    """
    if proof is None:
        return False
    named = {xref for q in proposals for xref in q.get('stream_xrefs') or []}
    return named <= set(proof) <= set(page.get_contents())


def apply_review_to_page(p, review, pn, *, watermark_proof=None):
    """Apply the review to page `p`: (rects to white-fill, image paints removed, rects left to the pixel fallback).

    `watermark_proof` is `_watermark_proof(p)` computed earlier on the same, unedited page; it is used instead of
    computing it again only while it fits the page (see `_proof_fits`), otherwise it is computed here as before.
    A given proof must not be reused after any stream of the page was edited: the guard checks which streams exist,
    not their bytes.
    """
    display_review = review
    if p.rotation:
        review = copy.deepcopy(review)
        for q in review['proposals']:
            q['rects'] = [list(fitz.Rect(r) * p.derotation_matrix) for r in q['rects']]
        review['manual_rects'] = [list(fitz.Rect(r) * p.derotation_matrix) for r in review['manual_rects']]
        review['protected_rects'] = [
            list(fitz.Rect(r) * p.derotation_matrix) for r in review.get('protected_rects', [])
        ]
    selected_watermarks = [q for q in display_review['proposals'] if q['selected'] and q['kind'] == 'WATERMARK_TEXT']
    if selected_watermarks:
        proof = watermark_proof if _proof_fits(p, watermark_proof, selected_watermarks) else _watermark_proof(p)
        safe = list(proof)
        for q in selected_watermarks:
            if not q.get('stream_xrefs') or not set(q['stream_xrefs']).issubset(
                set(_watermark_xrefs(proof, q['rects'][0]))
            ):
                raise ValueError(f'UNSAFE_WATERMARK_REMOVAL on page {pn}')
        targets = set(x for q in selected_watermarks for x in q.get('stream_xrefs') or [])
        partially_selected = any(
            not q['selected'] and targets.intersection(_watermark_xrefs(proof, q['rects'][0]))
            for q in display_review['proposals']
            if q['kind'] == 'WATERMARK_TEXT'
        )
        if not targets or not targets.issubset(set(safe)) or partially_selected:
            raise ValueError(f'UNSAFE_WATERMARK_REMOVAL on page {pn}')
        # A content stream may be shared by pages with different review choices.
        doc = p.parent
        source = b'\n'.join(doc.xref_stream(x) for x in p.get_contents() if x not in targets)
        replacement = doc.get_new_xref()
        doc.update_object(replacement, '<< >>')
        doc.update_stream(replacement, source)
        p.set_contents(replacement)
    # Logo and code frames often sit over text, so their image paint is removed rather than the frame white-filled.
    paint_kinds = {'IMAGE_REVIEW', 'SIGNATURE_IMAGE', 'CODE_IMAGE', 'HOSPITAL_LOGO'}
    image_rects = [r for q in review['proposals'] if q['selected'] and q['kind'] in paint_kinds for r in q['rects']]
    image_kinds = [
        q['kind'] for q in review['proposals'] if q['selected'] and q['kind'] in paint_kinds for _ in q['rects']
    ]
    validate_redaction_regions(image_rects, review.get('protected_rects', []), pn, image_kinds, p)
    removed_images = []
    selected_annots = [
        r for q in review['proposals'] if q['selected'] and q['kind'] == 'ANNOTATION_REVIEW' for r in q['rects']
    ]
    for a in list(p.annots() or []):
        matches = [i for i, r in enumerate(image_rects) if max(abs(x - y) for x, y in zip(a.rect, r)) < 0.5]
        if matches or any(max(abs(x - y) for x, y in zip(a.rect, r)) < 0.5 for r in selected_annots):
            p.delete_annot(a)
    selected_widgets = [
        r for q in review['proposals'] if q['selected'] and q['kind'] == 'WIDGET_REVIEW' for r in q['rects']
    ]
    for w in list(p.widgets() or []):
        if any(max(abs(x - y) for x, y in zip(w.rect & p.rect, r)) < 0.5 for r in selected_widgets):
            p.delete_widget(w)
    # Annotation/widget deletion is not proof that selected page-image pixels disappeared.
    p._image_info = None
    # Removing a logo/code stamp would show what another image holds under it (a scan): white-fill those instead.
    infos = p.get_image_info()

    def overlapped(rect):
        return any(
            fitz.Rect(info['bbox']).intersects(rect) and max(abs(a - b) for a, b in zip(info['bbox'], rect)) >= 0.5
            for info in infos
        )

    pending = [
        i
        for i in range(len(image_rects))
        if i not in removed_images
        and not (image_kinds[i] in {'CODE_IMAGE', 'HOSPITAL_LOGO'} and overlapped(image_rects[i]))
    ]
    removed_images.extend(pending[i] for i in remove_selected_image_paints(p, [image_rects[i] for i in pending]))
    fallback = [r for i, r in enumerate(image_rects) if i not in removed_images]
    text_regions = [
        (r, q['kind'])
        for q in review['proposals']
        if q['selected'] and q['kind'] not in paint_kinds | {'ANNOTATION_REVIEW', 'WIDGET_REVIEW', 'WATERMARK_TEXT'}
        for r in q['rects']
    ]
    rects = [r for r, _ in text_regions] + fallback + review['manual_rects']
    labels = (
        [kind for _, kind in text_regions] + ['IMAGE_REVIEW'] * len(fallback) + ['MANUAL'] * len(review['manual_rects'])
    )
    for q in review['proposals']:
        if q['selected'] and q['clinical_overlap']:
            raise ReviewError(
                f'Clinical overlap on page {pn}; deselect/correct before export',
                page=pn,
                kind=q['kind'],
                rect=[round(v) for v in q['rects'][0]] if q['rects'] else None,
            )
    validate_redaction_regions(rects, review.get('protected_rects', []), pn, labels, p)
    # Rectangles are physically erased on the final raster; do not rewrite source glyphs or grids.
    return rects, removed_images, fallback
