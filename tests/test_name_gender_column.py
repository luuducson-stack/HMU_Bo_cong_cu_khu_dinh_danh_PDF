import unittest
from hmu.detect import names
from hmu.detect import recognizers as h


def chars_for(text, boundary, gap):
    # one box per char, 6pt wide; everything from index `boundary` shifted right by `gap`
    return [
        (i, i + 1, [i * 6 + (gap if i >= boundary else 0), 10, i * 6 + 6 + (gap if i >= boundary else 0), 20], c)
        for i, c in enumerate(text)
    ]


class NameGenderColumn(unittest.TestCase):
    def run_case(self, text, gap):
        f = h.Finding('PATIENT_NAME', 0, len(text), 0.99, text, 'v20_strict_field')
        return names.name_geometry_valid(f, chars_for(text, text.rindex(' ') + 1, gap)), f

    def test_far_gender_cell_is_trimmed(self):
        ok, f = self.run_case('NGUYỄN VĂN THỬA Näm', 90)
        self.assertTrue(ok)
        self.assertEqual((f.text, f.end), ('NGUYỄN VĂN THỬA', 15))

    def test_contiguous_given_name_nam_is_kept(self):
        ok, f = self.run_case('NGUYỄN VĂN NAM', 0)
        self.assertTrue(ok)
        self.assertEqual(f.text, 'NGUYỄN VĂN NAM')

    def test_far_other_word_still_needs_review(self):
        ok, f = self.run_case('NGUYỄN VĂN THỬA KHOA', 90)
        self.assertFalse(ok)
        self.assertEqual(f.text, 'NGUYỄN VĂN THỬA KHOA')

    def test_clinical_headings_are_not_names(self):
        for v in ('ĐÔNG MÁU', 'HÔ HẤP', 'HÖ HAP', 'DONG MAU'):
            self.assertFalse(h._valid('PERSON_NAME_UNCLASSIFIED', v), v)
        self.assertTrue(h._valid('PERSON_NAME_UNCLASSIFIED', 'Hồ Văn Hải'))


if __name__ == '__main__':
    unittest.main()
