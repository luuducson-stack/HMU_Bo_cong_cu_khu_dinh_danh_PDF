"""Vietnamese error messages that say WHERE the problem is (page, region, code) — requested 10/11/2026."""
import ast
import json
from pathlib import Path
import re
import tempfile
import unittest

import fitz

import engine
from error_pipeline import record_error_event, vi_message
from test_queue_qc_improvements import make_pdf

VIETNAMESE = re.compile(r'[ạảãàáâầấẩẫậăằắẳẵặèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]', re.I)
SOURCES = ('engine', 'app', 'batch', 'delivery', 'output_qc', 'ocr_helper', 'batch_worker', 'batch_runtime')


class LocatedExportErrors(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_clinical_overlap_names_page_region_code_and_file(self):
        job = self.root / 'job'
        data = engine.prepare(make_pdf(self.root / 'src.pdf'), job, case_xml_index=[])
        data['pages'][0]['manual_rects'] = [[25, 105, 170, 125]]  # hand-drawn box over the ICD-10 code C34
        data['pages'][0]['reviewed'] = True
        engine.save_json(job / 'review.json', data)
        with self.assertRaises(engine.ReviewError) as caught:
            engine.export(job)
        where = caught.exception.where
        self.assertEqual((where['page'], where['kind'], where['code'], where['file']), (1, 'MANUAL', 'C34', 'src.pdf'))
        message = vi_message(str(caught.exception), where)
        for part in ('Trang 1', 'khoanh tay', 'C34', 'thu hẹp'):
            self.assertIn(part, message)
        self.assertNotIn('Clinical overlap', message)

    def test_unreviewed_pages_are_listed_and_a_draft_is_suggested(self):
        pdf = self.root / 'two.pdf'
        with fitz.open() as doc:
            for _ in range(2):
                doc.new_page(width=300, height=200).insert_text((20, 40), 'Phieu kham')
            doc.save(pdf)
        job = self.root / 'job'
        engine.prepare(pdf, job, case_xml_index=[])
        with self.assertRaises(engine.ReviewError) as caught:
            engine.export(job)
        self.assertEqual((caught.exception.where['pages'], caught.exception.where['file']), ([1, 2], 'two.pdf'))
        message = vi_message(str(caught.exception), caught.exception.where)
        for part in ('Chưa duyệt hết', '1, 2', 'bản nháp'):
            self.assertIn(part, message)

    def test_message_without_details_still_gives_the_page(self):
        self.assertEqual(vi_message('Clinical overlap on page 2; correct the selected region'),
                         'Trang 2: vùng che chạm vào chữ lâm sàng cần giữ. Hãy bỏ chọn hoặc thu hẹp vùng che rồi xuất lại.')


class Catalogue(unittest.TestCase):
    @staticmethod
    def raised_messages():
        for module in SOURCES:
            for node in ast.walk(ast.parse(Path(f'{module}.py').read_text(encoding='utf8'))):
                if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args):
                    continue
                arg = node.exc.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    yield module, node.lineno, arg.value
                elif isinstance(arg, ast.JoinedStr):  # f-string: fill every {…} with 1
                    yield module, node.lineno, ''.join(p.value if isinstance(p, ast.Constant) else '1' for p in arg.values)

    def test_every_raised_message_has_an_explicit_vietnamese_translation(self):
        missing = [(m, n, text) for m, n, text in self.raised_messages()
                   if not VIETNAMESE.search(text) and (vi_message(text) == text or vi_message(text).startswith('Lỗi hệ thống'))]
        self.assertEqual(missing, [], 'add these English messages to error_pipeline._CATALOGUE')

    def test_unknown_english_text_still_comes_out_in_vietnamese(self):
        self.assertTrue(vi_message('Something odd happened').startswith('Lỗi hệ thống: '))

    def test_vietnamese_text_is_left_alone(self):
        self.assertEqual(vi_message('Cần duyệt tất cả trang trước khi xuất'), 'Cần duyệt tất cả trang trước khi xuất')


class RecordedErrors(unittest.TestCase):
    def test_record_keeps_the_original_for_developers(self):
        record = record_error_event(None, ValueError('Empty PDF'), stage='OPEN_PATH')
        self.assertEqual(record['message'], 'PDF trống (không có trang nào).')
        self.assertEqual(record['message_original'], 'Empty PDF')
        self.assertIn('PDF trống', record['root_cause'])

    def test_error_with_a_location_is_a_file_error_named_after_its_file(self):
        error = engine.ReviewError('Review all pages, or export a draft for review', pages=[1, 2], file='a.pdf')
        record = record_error_event(None, error, stage='EXPORT')
        self.assertEqual((record['category'], record['source_file']), ('FILE_ERROR', 'a.pdf'))

    def test_record_carries_where_and_a_vietnamese_located_message(self):
        error = engine.ReviewError('Clinical overlap on page 2; correct the selected region', page=2, kind='SIGNATURE_IMAGE', code='N15', file='a.pdf')
        record = record_error_event(None, error, stage='EXPORT')
        self.assertEqual(record['where'], dict(page=2, kind='SIGNATURE_IMAGE', code='N15', file='a.pdf'))
        self.assertIn('Trang 2', record['message'])
        self.assertIn('vùng ký', record['message'])
        self.assertTrue(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
