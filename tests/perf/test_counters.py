import json
import unittest

import fitz

from perf.counters import count_calls


def three_page_doc():
    doc = fitz.open()
    for n in range(3):
        doc.new_page().insert_text((40, 60), f'page {n}')
    return doc


class CountCallsTests(unittest.TestCase):
    def test_counts_per_page_and_still_returns_real_result(self):
        with three_page_doc() as doc:
            with count_calls('fitz.Page.get_textpage', by_page=True) as c:
                words = [(p.get_text('words'), p.get_text('words')) for p in doc]
            self.assertEqual(c, {0: 2, 1: 2, 2: 2})
            self.assertEqual(words[0][0][0][4], 'page')

    def test_counts_a_plain_function_under_total(self):
        with count_calls('json.loads') as c:
            self.assertEqual(json.loads('1') + json.loads('2'), 3)
        self.assertEqual(c, {'total': 2})

    def test_original_function_is_restored_on_exit(self):
        before = json.loads
        with count_calls('json.loads'):
            pass
        self.assertIs(json.loads, before)

    def test_resolves_an_attribute_of_a_nested_module_object(self):
        with count_calls('pymupdf.mupdf.fz_md5_pixmap2') as c:
            pass
        self.assertEqual(c, {})


if __name__ == '__main__':
    unittest.main()
