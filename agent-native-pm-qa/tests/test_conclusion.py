"""Run offline; no Feishu access required."""
from pathlib import Path
import unittest

from scripts.check_conclusion import check


class ConclusionTests(unittest.TestCase):
    def test_sample_cell(self):
        sample = (Path(__file__).resolve().parents[1] / 'references/example.md').read_text(encoding='utf-8')
        body = sample.split('```text\n')[-1].split('```')[0]
        self.assertEqual(check(body), 2)

    def test_text_with_numbers_and_real_business_terms(self):
        self.assertEqual(check('1. 周期为 4～12 周，含首尾。\r\n\r\n2. 用户未登记器械时，仍可查看课程表。'), 2)
        self.assertEqual(check('1. 上报后可查看图表。'), 1)

    def test_incomplete_or_broken_numbering(self):
        for text in ('', '总结', '1. ', '1. 正文\n3. 例外', '1. 正文\n1. 重复', '1. 正文\n未编号'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                check(text)

    def test_visual_or_external_dependencies(self):
        for item in ('|条件|结果|', '日期\t课程', '![图](a.png)', '```mermaid',
                     '<svg>', '<table>', '如图所示。', '见下表。', '详见图2。', '以上图为准。',
                     'https://example.invalid', '[附件](file.pdf)'):
            with self.subTest(item=item), self.assertRaises(ValueError):
                check('1. 已确认的条件。\n2. ' + item)
