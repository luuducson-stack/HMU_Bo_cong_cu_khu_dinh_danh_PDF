"""A page is proved once per prepare, and the proof reads the page with fewer extractions and the same answer.

`_old_*` are `hmu.pdf.watermark._non_watermark_state`, `rotated_watermark_rects` and `_watermark_proof` as they were
before Task 6, copied verbatim (only the names they call are renamed).
"""

import hashlib
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from pypdf.generic import ContentStream, DecodedStreamObject

from benchmarks.benchmark_workflow import build_pdf
from hmu.detect import pipeline
from hmu.detect.recognizers import WATERMARK_RE
from hmu.jobs import audit
from hmu.pdf import export as pdf_export
from hmu.pdf import redact, watermark
from perf.counters import count_calls

MARK = 'Ho Thi Minh Chau_20260803161916'
NOT_GIVEN = object()


def _old_non_watermark_state(page):
    lines = []
    for block in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', []):
            if WATERMARK_RE.fullmatch(''.join(x['text'] for x in line['spans']).strip()):
                continue
            lines.append([(x['text'], x['bbox'], x['font'], x['size'], x['color']) for x in line['spans']])
    # Removing a text paint shifts sequence/block indices without changing appearance.
    drawings = [{k: v for k, v in item.items() if k != 'seqno'} for item in page.get_drawings()]
    images = [{k: v for k, v in item.items() if k != 'number'} for item in page.get_image_info()]
    return lines, drawings, images


def _old_rotated_watermark_rects(page):
    """Detect rotated watermark spans (e.g. Hồ Thị Minh Châu_20260803161916) directly from page dict."""
    out = []
    for b in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in b.get('lines', []):
            if abs(line['dir'][1]) > 0.1:
                txt = ''.join(s['text'] for s in line['spans']).strip()
                if WATERMARK_RE.fullmatch(txt):
                    out.append((txt, [round(v, 3) for v in (fitz.Rect(line['bbox']) * page.rotation_matrix)]))
    return out


def _old_watermark_proof(page):
    """Prove isolated text removal; compare semantic appearance, not sequence indices."""
    result = {}
    doc = page.parent
    marks_before = _old_rotated_watermark_rects(page)
    if not marks_before:
        return result
    before = _old_non_watermark_state(page)
    text_before = page.get_text()
    for xref in page.get_contents():
        raw = doc.xref_stream(xref)
        # A decoded text-paint stream must contain a BT operator.
        if not raw or b'BT' not in raw:
            continue
        stream = DecodedStreamObject()
        stream.set_data(raw)
        try:
            operations = ContentStream(stream, None).operations
            allowed = {
                b'q',
                b'Q',
                b'cm',
                b'BT',
                b'ET',
                b'Tm',
                b'Tf',
                b'TL',
                b'Td',
                b'TD',
                b'Tj',
                b'TJ',
                b"'",
                b'"',
                b'Tc',
                b'Tw',
                b'Tz',
                b'Ts',
                b'Tr',
                b'rg',
                b'RG',
                b'g',
                b'G',
                b'k',
                b'K',
                b'gs',
            }
            if any(op not in allowed for _, op in operations):
                continue
            if not operations or operations[0][1] != b'q' or operations[-1][1] != b'Q':
                continue
            balance = 0
            unscoped = False
            for _, op in operations:
                if op == b'q':
                    balance += 1
                elif op == b'Q':
                    balance -= 1
                elif balance == 0:
                    unscoped = True
                if balance < 0:
                    unscoped = True
                    break
            if balance or unscoped:
                continue
            doc.update_stream(xref, b'')
            marks_after = _old_rotated_watermark_rects(page)
            removed = [r for t, r in marks_before if (t, r) not in marks_after]
            if not removed:
                continue
            if text_before != page.get_text() and before == _old_non_watermark_state(page):
                result[xref] = removed
        finally:
            doc.update_stream(xref, raw)
    return result


# -- fixtures: every kind of watermark page the other tests build, plus the cases the shortcuts in the proof touch ----


def _save(doc, path):
    doc.save(path)
    doc.close()


def _clinical(page):
    page.insert_text((30, 60), 'Ho ten: Nguyen Van An')
    page.insert_text((30, 120), 'Clinical C34 / Glucose 5.2')


def _append_stream(doc, page, data):
    xref = doc.get_new_xref()
    doc.update_object(xref, '<< >>')
    doc.update_stream(xref, data)
    refs = ' '.join(f'{x} 0 R' for x in [*page.get_contents(), xref])
    doc.xref_set_key(page.xref, 'Contents', f'[{refs}]')


def _benchmark(path):
    build_pdf(path, 4, 'watermark')


def _benchmark_rotated(rotation):
    def build(path):
        build_pdf(path, 3, 'watermark')
        with fitz.open(path) as doc:
            for page in doc:
                page.set_rotation(rotation)
            doc.save(path.with_name('r_' + path.name))
        path.with_name('r_' + path.name).replace(path)

    return build


def _upright(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), MARK, rotate=90)
    _save(doc, path)


def _merged_stream(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), MARK, rotate=90)
    page.clean_contents()
    _save(doc, path)


def _merged_and_own_stream(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), MARK, rotate=90)
    page.clean_contents()
    page.insert_text((450, 500), 'Tran Thi Mai_20260803161916', rotate=90)
    _save(doc, path)


def _unscoped(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), MARK, rotate=90)
    xref = page.get_contents()[-1]
    doc.update_stream(xref, doc.xref_stream(xref).strip()[1:-1])
    _save(doc, path)


def _shared_by_two_pages(path):
    doc = fitz.open()
    first = doc.new_page(width=600, height=800)
    first.insert_text((200, 500), MARK, rotate=90)
    shared = first.get_contents()[-1]
    second = doc.new_page(width=600, height=800)
    second.insert_text((30, 50), 'Clinical C34')
    own = second.get_contents()[0]
    doc.xref_set_key(second.xref, 'Contents', f'[{own} 0 R {shared} 0 R]')
    _save(doc, path)


def _diagonal(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((30, 120), 'Clinical C34 / Glucose 5.2', fontsize=12)
    origin = fitz.Point(20, 250)
    page.insert_text(origin, MARK, fontsize=12, morph=(origin, fitz.Matrix(45)))
    _save(doc, path)


def _mark_graphics_and_image(path):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 50), False)
    pix.clear_with(140)
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((200, 500), MARK, rotate=90)
    page.insert_text((30, 120), 'Clinical C34 / Glucose 5.2')
    page.draw_line((30, 140), (250, 140), color=(0, 0, 0))
    page.insert_image(fitz.Rect(30, 200, 110, 250), stream=pix.tobytes('png'))
    _save(doc, path)


def _image_under_mark(path):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 80, 50), False)
    pix.clear_with(200)
    doc = fitz.open()
    for rotation in (0, 90):
        page = doc.new_page(width=600, height=800)
        page.insert_image(fitz.Rect(180, 380, 330, 520), stream=pix.tobytes('png'))
        page.insert_text((200, 500), MARK, rotate=90)
        page.insert_text((30, 120), 'Clinical C34 / Glucose 5.2')
        page.set_rotation(rotation)
    _save(doc, path)


def _graphics_only_streams(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((200, 500), MARK, rotate=90)
    for i in range(40):
        page.draw_line((30 + i * 5, 140), (33 + i * 5, 145), color=(0, 0, 0))
    _save(doc, path)


def _many_clinical_lines(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((200, 500), MARK, rotate=90)
    for i in range(8):
        page.insert_text((30, 50 + i * 20), 'Clinical result ' + str(i))
    _save(doc, path)


def _two_marks(path):
    doc = fitz.open()
    page = doc.new_page(width=500, height=500)
    page.insert_text((50, 60), 'Clinical C34')
    page.insert_text((150, 300), MARK, rotate=90)
    page.insert_text((350, 300), MARK, rotate=90)
    _save(doc, path)


def _safe_and_unsafe_stream(path):
    doc = fitz.open()
    page = doc.new_page(width=500, height=500)
    page.insert_text((100, 350), MARK, rotate=90)
    safe = page.get_contents()[-1]
    page.insert_text((300, 350), MARK, rotate=90)
    unsafe = page.get_contents()[-1]
    page.insert_text((30, 60), 'Clinical C34')
    clinical = page.get_contents()[-1]
    doc.update_stream(unsafe, doc.xref_stream(unsafe) + doc.xref_stream(clinical))
    doc.xref_set_key(page.xref, 'Contents', f'[{safe} 0 R {unsafe} 0 R]')
    _save(doc, path)


def _two_marks_in_one_stream(path):
    doc = fitz.open()
    page = doc.new_page(width=500, height=500)
    for x in (100, 300):
        page.insert_text((x, 350), MARK, rotate=90)
    joined = doc.get_new_xref()
    doc.update_object(joined, '<< >>')
    doc.update_stream(joined, b'\n'.join(doc.xref_stream(x) for x in page.get_contents()))
    page.set_contents(joined)
    _save(doc, path)


def _three_marks(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    page.insert_text((40, 60), '1. Ho va ten: CAO THI SUONG', fontsize=12)
    for y in (120, 220, 320):
        page.insert_text((100, y), MARK, fontsize=10, rotate=90)
    _save(doc, path)


def _no_mark(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), 'Clinical C34', rotate=90)
    _save(doc, path)


def _mark_and_text_in_one_stream(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    writer = fitz.TextWriter(page.rect)
    writer.append((30, 60), 'Clinical C34 / Glucose 5.2', fontsize=12)
    writer.append((200, 500), MARK, fontsize=12)
    writer.write_text(page, morph=None)
    page.insert_text((300, 500), MARK, rotate=90)
    _save(doc, path)


def _text_block_without_text(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_font(fontname='helv')
    _append_stream(doc, page, b'q\nBT\n/helv 12 Tf\n1 0 0 1 40 40 Tm\nET\nQ\n')
    page.insert_text((280, 400), MARK, rotate=90)
    _append_stream(doc, page, b'q BT 0 Tr 3 Tc ET Q')
    _save(doc, path)


def _mark_stream_that_draws(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_text((280, 400), MARK, rotate=90)
    xref = page.get_contents()[-1]
    doc.update_stream(xref, doc.xref_stream(xref).rstrip()[:-1] + b'0 0 5 5 re f\nQ\n')
    _save(doc, path)


def _quote_operators(path):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    _clinical(page)
    page.insert_font(fontname='helv')
    _append_stream(
        doc,
        page,
        b'q 0.866 0.5 -0.5 0.866 100 100 cm BT /helv 12 Tf 14 TL 0 0 Td (' + MARK.encode() + b") ' ET Q",
    )
    _append_stream(
        doc,
        page,
        b'q 0 1 -1 0 400 300 cm BT /helv 12 Tf 1 0 0 1 0 0 Tm 0 0 (' + MARK.encode() + b') " ET Q',
    )
    _save(doc, path)


FIXTURES = {
    'benchmark watermark': _benchmark,
    'benchmark watermark, page rotation 90': _benchmark_rotated(90),
    'benchmark watermark, page rotation 270': _benchmark_rotated(270),
    'one upright page with a rotated mark': _upright,
    'mark merged into the clinical stream (unsafe)': _merged_stream,
    'merged mark and a second mark in its own stream': _merged_and_own_stream,
    'unscoped graphics state': _unscoped,
    'stream shared by two pages': _shared_by_two_pages,
    'diagonal mark': _diagonal,
    'mark, graphics and an image': _mark_graphics_and_image,
    'image under the mark, rotated page too': _image_under_mark,
    'graphics-only streams': _graphics_only_streams,
    'many clinical lines': _many_clinical_lines,
    'two marks, two streams': _two_marks,
    'one safe stream and one unsafe stream': _safe_and_unsafe_stream,
    'two marks in one stream': _two_marks_in_one_stream,
    'three marks': _three_marks,
    'no mark at all': _no_mark,
    'mark and text written by one TextWriter': _mark_and_text_in_one_stream,
    'text blocks that show nothing': _text_block_without_text,
    'mark stream that also draws': _mark_stream_that_draws,
    "streams that show text with ' and \"": _quote_operators,
}


def _contents(doc, page):
    return [doc.xref_stream(x) for x in page.get_contents()]


def _pixels(page):
    return hashlib.sha256(page.get_pixmap(dpi=50, alpha=False).samples).hexdigest()


class WatermarkProofTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def source(self, kind, pages):
        path = self.tmp / f'{kind}_{pages}.pdf'
        build_pdf(path, pages, kind)
        return path

    def review_for(self, page):
        marks = watermark.rotated_watermark_rects(page)
        proposals = [
            {
                'kind': 'WATERMARK_TEXT',
                'selected': True,
                'clinical_overlap': False,
                'rects': [rect],
                'stream_xrefs': watermark.watermark_streams(page, rect),
            }
            for _, rect in marks
        ]
        return {'proposals': proposals, 'manual_rects': []}

    # -- the proof itself ------------------------------------------------------------------------------------------

    def test_proof_unchanged(self):
        proved = unproved = 0
        for name, build in FIXTURES.items():
            path = self.tmp / (re.sub(r'\W+', '_', name) + '.pdf')
            build(path)
            with self.subTest(fixture=name), fitz.open(path) as old_doc, fitz.open(path) as new_doc:
                for number in range(len(new_doc)):
                    old_page, page = old_doc[number], new_doc[number]
                    streams, pixels = _contents(new_doc, page), _pixels(page)
                    expected = _old_watermark_proof(old_page)
                    actual = watermark._watermark_proof(page)
                    self.assertEqual(list(actual.items()), list(expected.items()), (name, number))
                    # The edited streams are put back as they were, so the page reads and renders as before.
                    self.assertEqual(_contents(new_doc, page), streams)
                    self.assertEqual(page.get_contents(), old_page.get_contents())
                    self.assertEqual(_pixels(page), pixels)
                    self.assertEqual(page.get_text(), old_page.get_text())
                    proved += bool(expected)
                    marks = {tuple(rect) for _, rect in watermark.rotated_watermark_rects(page)}
                    unproved += bool(marks - {tuple(rect) for rects in expected.values() for rect in rects})
        # The comparison is not vacuous: pages with a mark that can be proved and with one that cannot are both here.
        self.assertGreaterEqual(proved, 20)
        self.assertGreaterEqual(unproved, 4)

    def test_proof_of_the_benchmark_page_has_one_removable_stream(self):
        with fitz.open(self.source('watermark', 2)) as doc:
            for page in doc:
                proof = watermark._watermark_proof(page)
                self.assertEqual(len(proof), 1)
                self.assertEqual(list(proof), [page.get_contents()[10]])

    def test_extraction_flags_are_shared(self):
        # One TextPage serves get_text('dict') without images and get_text(): they must use the same flags.
        self.assertEqual(fitz.TEXTFLAGS_TEXT, fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)

    def test_streams_without_a_text_operator_are_not_parsed(self):
        path = self.tmp / 'nothing.pdf'
        _text_block_without_text(path)
        with fitz.open(path) as doc:
            page = doc[0]
            with patch.object(watermark, 'ContentStream', wraps=watermark.ContentStream) as parsed:
                proof = watermark._watermark_proof(page)
            self.assertTrue(proof)
            # 3 clinical/mark streams show text; the 2 appended streams (BT .. ET without Tj/TJ/'/") do not.
            self.assertEqual(parsed.call_count, 3)

    def test_state_and_marks_read_the_given_dict_not_the_page(self):
        with fitz.open(self.source('watermark', 1)) as doc:
            page = doc[0]
            tree = page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
            with count_calls('fitz.Page.get_textpage', by_page=True) as builds:
                marks = watermark.rotated_watermark_rects(page, tree)
                lines, _, _ = watermark._non_watermark_state(page, tree)
            self.assertEqual(marks, _old_rotated_watermark_rects(page))
            # Only the image list builds a TextPage of its own.
            self.assertEqual(builds[0], 1)
            self.assertEqual(lines, _old_non_watermark_state(page)[0])

    # -- prepare ---------------------------------------------------------------------------------------------------

    def test_proof_calls_per_page(self):
        source = self.source('watermark', 6)
        with (
            count_calls('hmu.detect.pipeline._watermark_proof') as in_pipeline,
            count_calls('hmu.pdf.redact._watermark_proof') as in_audit,
        ):
            data = pipeline.prepare(source, self.tmp / 'job')
        marked = [p for p in data['pages'] if any(q['kind'] == 'WATERMARK_TEXT' for q in p['proposals'])]
        self.assertEqual(len(marked), 6)
        self.assertEqual(in_pipeline['total'] + in_audit['total'], 6, (dict(in_pipeline), dict(in_audit)))

    def test_textpage_builds_watermark(self):
        source = self.source('watermark', 6)
        with count_calls('fitz.Page.get_textpage', by_page=True) as builds:
            pipeline.prepare(source, self.tmp / 'job')
        self.assertEqual(sorted(builds), list(range(6)))
        self.assertLessEqual(max(builds.values()), MAX_TEXTPAGE_BUILDS_PER_WATERMARK_PAGE, dict(builds))

    def test_audit_gets_the_proof_of_prepare_and_it_is_the_proof_of_the_saved_file(self):
        source = self.source('watermark', 3)
        job = self.tmp / 'job'
        with patch.object(audit, 'apply_review_to_page', wraps=redact.apply_review_to_page) as applied:
            data = pipeline.prepare(source, job)
        self.assertEqual(applied.call_count, 3)
        # The audit re-opens working_private.pdf, so the xrefs the proof names must be those of the saved file.
        with fitz.open(job / 'working_private.pdf') as saved:
            for call, page in zip(applied.call_args_list, data['pages']):
                proof = call.kwargs['watermark_proof']
                self.assertEqual(list(proof), [saved[page['page'] - 1].get_contents()[10]])
                self.assertEqual(proof, watermark._watermark_proof(saved[page['page'] - 1]))
                wm = [q for q in page['proposals'] if q['kind'] == 'WATERMARK_TEXT']
                self.assertEqual([q['stream_xrefs'] for q in wm], [list(proof)])

    def test_prepare_audit_with_and_without_the_proof_is_the_same(self):
        source = self.source('watermark', 3)

        def audit_of(job, drop_proofs):
            real = audit.generate_audit_markdown

            def generate(job_dir, data, **kwargs):
                return real(job_dir, data, **({} if drop_proofs else kwargs))

            with patch.object(pipeline, 'generate_audit_markdown', generate):
                pipeline.prepare(source, self.tmp / job)
            return (self.tmp / job / 'AUDIT_SUMMARY.md').read_text(encoding='utf8').split('\n', 1)[1]

        with count_calls('hmu.pdf.redact._watermark_proof') as recomputed:
            old = audit_of('old', True)
        self.assertEqual(recomputed['total'], 3)
        with count_calls('hmu.pdf.redact._watermark_proof') as reused:
            new = audit_of('new', False)
        self.assertEqual(reused['total'], 0)
        self.assertIn('WATERMARK_TEXT', new)
        self.assertEqual(new, old)  # the first line has the random job id

    def test_export_of_watermark_pages_is_the_same_with_and_without_the_proof(self):
        # Rider of Task 2: three pages, one stream removed from each, rasters equal to the old path (proof recomputed).
        source = self.source('watermark', 3)

        def run(job, drop_proofs):
            real = audit.generate_audit_markdown

            def generate(job_dir, data, **kwargs):
                return real(job_dir, data, **({} if drop_proofs else kwargs))

            with patch.object(pipeline, 'generate_audit_markdown', generate):
                pipeline.prepare(source, self.tmp / job)
            output, qc = pdf_export.export(self.tmp / job, approve_all=True)
            with fitz.open(output) as result:
                return [p['watermark_streams_removed'] for p in qc['page_results']], [
                    hashlib.sha256(page.get_pixmap(dpi=100, alpha=False).samples).hexdigest() for page in result
                ]

        old_removed, old_pixels = run('old', True)
        new_removed, new_pixels = run('new', False)
        self.assertEqual(old_removed, [1, 1, 1])
        self.assertEqual(new_removed, [1, 1, 1])
        self.assertEqual(new_pixels, old_pixels)
        self.assertEqual(len(set(new_pixels)), 1)  # the three pages are the same page

    # -- apply_review_to_page: a given proof is used only while it fits the page ----------------------------------

    def apply(self, review, proof=NOT_GIVEN):
        """Apply `review` to page 1 of a fresh copy of apply.pdf: (calls to the proof in redact, outcome)."""
        with fitz.open(self.tmp / 'apply.pdf') as doc, count_calls('hmu.pdf.redact._watermark_proof') as calls:
            page = doc[0]
            given = {} if proof is NOT_GIVEN else {'watermark_proof': proof}
            outcome = redact.apply_review_to_page(page, review, 1, **given)
            return calls['total'], (outcome, page.get_text(), _contents(doc, page), _pixels(page))

    def fixture(self):
        path = self.tmp / 'apply.pdf'
        build_pdf(path, 2, 'watermark')
        with fitz.open(path) as doc:
            reviews = [self.review_for(doc[i]) for i in range(2)]
            proofs = [watermark._watermark_proof(doc[i]) for i in range(2)]
        return reviews, proofs

    def test_a_proof_that_fits_replaces_the_computation(self):
        reviews, proofs = self.fixture()
        old_calls, old = self.apply(reviews[0], None)
        calls, reused = self.apply(reviews[0], proofs[0])
        self.assertEqual((old_calls, calls), (1, 0))
        self.assertEqual(reused, old)
        self.assertNotIn('Chau', old[1])

    def test_default_computes_the_proof_as_before(self):
        reviews, _ = self.fixture()
        calls, _ = self.apply(reviews[0])
        self.assertEqual(calls, 1)

    def test_a_proof_of_other_streams_is_recomputed(self):
        reviews, proofs = self.fixture()
        _, old = self.apply(reviews[0], None)
        self.assertTrue(proofs[1])
        self.assertFalse(set(proofs[1]) & set(proofs[0]))
        for name, foreign in (
            ('another page', proofs[1]),
            ('no such stream', {10**6: [[0, 0, 1, 1]]}),
            ('real stream and a foreign one', {**proofs[0], 10**6: [[0, 0, 1, 1]]}),
        ):
            with self.subTest(proof=name):
                calls, outcome = self.apply(reviews[0], foreign)
                self.assertEqual(calls, 1)
                self.assertEqual(outcome, old)

    def test_a_proof_that_leaves_out_what_the_proposals_name_is_recomputed(self):
        reviews, _ = self.fixture()
        _, old = self.apply(reviews[0], None)
        calls, outcome = self.apply(reviews[0], {})
        self.assertEqual(calls, 1)
        self.assertEqual(outcome, old)

    def test_proposals_naming_streams_the_page_does_not_have_are_refused_as_before(self):
        reviews, proofs = self.fixture()
        stale = {'proposals': [{**q, 'stream_xrefs': [10**6]} for q in reviews[0]['proposals']], 'manual_rects': []}
        for proof in (None, proofs[0]):
            with self.subTest(proof=proof is not None), self.assertRaisesRegex(ValueError, 'UNSAFE_WATERMARK_REMOVAL'):
                self.apply(stale, proof)

    def test_a_proof_is_not_needed_without_a_selected_watermark(self):
        reviews, proofs = self.fixture()
        review = {'proposals': [{**q, 'selected': False} for q in reviews[0]['proposals']], 'manual_rects': []}
        calls, outcome = self.apply(review, proofs[1])
        self.assertEqual(calls, 0)
        self.assertIn('Chau', outcome[1])


# Was 43. Per page of the benchmark file (11 streams that show text, 400 that only draw): 6 as on any native page (OCR
# pass 2, char_map, rules 1, image list 1, audit 1; the rotated-mark check reads the cached dict), and the proof: 1 for
# the page as it is + 1 image list, 1 for each of the 11 streams it empties, 1 image list after the one it proves.
# The brief asked for 12; below this the answer would have to come from fewer trials, and no stream can be left out
# without knowing what it paints.
MAX_TEXTPAGE_BUILDS_PER_WATERMARK_PAGE = 20

if __name__ == '__main__':
    unittest.main()
