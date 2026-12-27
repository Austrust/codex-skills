"""Offline BOM checks. No browser, scene projection or PDF generation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build


def item(qty=1, unit='件', kind='new', **fields):
    return dict(qty=qty, unit=unit, kind=kind, **fields)


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.data = build.load_data(build.HERE.parent / 'examples' / 'stand.json')
        self.base = self.data['parts']['A']
        self.first, self.second = [step['parts'] for step in self.data['steps']]
        del self.data['overview']['scene']
        self.data['overview']['figure'] = 'verified.svg'
        for step in self.data['steps']:
            del step['scene']
            step['figure'] = 'verified.svg'
            step['figureReason'] = '仅有实物近照，按图中接口标记对位。'

    def test_stand_and_figure_only(self):
        with TemporaryDirectory() as tmp, patch.object(build, 'diagram', side_effect=AssertionError):
            root = Path(tmp)
            (root / 'verified.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
            build.review(self.data)
            pages, models = build.pages(self.data, root)
            self.assertEqual(models, [[], []])
            self.assertIn('data:image/svg+xml', pages)
            self.assertIn('A · 底座</b>　新增 1 件', pages)
            self.assertIn('A · 底座</b>　沿用 1 件', pages)
            html = build.build(self.data, root)
            self.assertIn('A　底座</b>　1 件', html)
            self.assertIn('href="#am2">第 2 步 · 沿用 1 件', html)

    def test_legacy(self):
        self.base.pop('unit')
        self.base['total'] = '1 件'
        del self.second['A']
        self.data['steps'][1]['other'] = '沿用第 1 步底座组件'
        for value in ('1件', '1 件', 1, '1'):
            with self.subTest(value=value):
                self.first['A'] = value
                _, rows = build.check_materials(self.data)
                self.assertIn(('A', '新增 1 件'), rows[0])

    def test_bad_amounts_fail_before_images(self):
        for bad in ('-1 件', '99 件', '1 kg', '约 1 件', '1-2 件', '1 件/包', [],
                    item(-1), item(0), item(99), item(True), item(None), item('NaN'),
                    item(float('inf')), item(unit='kg'), item(unit=''), item(kind='unknown')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, '第 1 步物料 A'):
                self.first['A'] = bad
                build.pages(self.data, Path('.'))

    def test_bad_totals(self):
        for bad in (-1, 0, False, 'Infinity', '约 1'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, '清单 A'):
                self.base['total'] = bad
                build.check_materials(self.data)

    def test_missing_and_conflicting_units(self):
        self.first['A'] = {'qty': 1}
        with self.assertRaisesRegex(ValueError, '缺少单位'):
            build.check_materials(self.data)
        self.first['A'] = item()
        self.second['A'] = item(unit='包', kind='reuse')
        with self.assertRaisesRegex(ValueError, '单位 包'):
            build.check_materials(self.data)
        self.base['total'] = '1 包'
        with self.assertRaisesRegex(ValueError, '清单 A'):
            build.check_materials(self.data)

    def test_unaccounted_and_unknown(self):
        self.base['total'] = 2
        self.data['steps'][1]['other'] = '备用 1 件'
        with self.assertRaisesRegex(ValueError, '余量去向'):
            build.build(self.data, Path('.'))
        self.first['X'] = item()
        with self.assertRaisesRegex(ValueError, 'X 不在清单'):
            build.check_materials(self.data)

    def test_discrete_parts_cannot_be_split_in_half(self):
        self.first['A'] = self.second['A'] = item(0.5)
        with self.assertRaisesRegex(ValueError, '整数'):
            build.check_materials(self.data)

    def test_split_quantities(self):
        self.base.update(total=0.3, unit='m')
        self.first['A'] = item(0.1, 'm')
        self.second['A'] = item(0.2, 'm')
        build.check_materials(self.data)
        self.second['A'] = item('0.20000000000000000001', 'm')
        with self.assertRaisesRegex(ValueError, '累计'):
            build.check_materials(self.data)

    def test_tiny_overrun_is_not_rounded_away(self):
        self.base['unit'] = 'm'
        self.first['A'] = item(1, 'm')
        self.second['A'] = item('1e-100', 'm')
        with self.assertRaises(ValueError):
            build.check_materials(self.data)

    def test_reuse_does_not_deplete_prior_installations(self):
        self.data['steps'].append({'parts': {'A': item(kind='reuse')}})
        build.check_materials(self.data)
        self.second['A'] = item()
        with self.assertRaisesRegex(ValueError, '第 2 步物料 A 累计'):
            build.check_materials(self.data)

    def test_reuse_requires_earlier_installation(self):
        reuse = item(kind='reuse')
        for first, second in ((reuse, item()), ([item(), reuse], reuse), (item(), [reuse, reuse]),
                              (item(kind='spare', reason='备用'), reuse)):
            with self.subTest(first=first, second=second), self.assertRaisesRegex(ValueError, '沿用量'):
                self.first['A'], self.second['A'] = first, second
                build.check_materials(self.data)

    def test_allocations_require_reason_and_count_once(self):
        self.base['total'] = 2
        for kind in ('conditional', 'spare', 'alternative', 'excluded'):
            with self.subTest(kind=kind):
                extra = item(kind=kind, reason=' ')
                self.first['A'] = [item(), extra]
                with self.assertRaisesRegex(ValueError, '原因或条件'):
                    build.check_materials(self.data)
                extra['reason'] = '条件 <A>'
                with patch.object(build, 'image', return_value='stub'):
                    html = build.build(self.data, Path('.'))
                self.assertEqual(html.count(f'{build.KINDS[kind]} 1 件 · 条件 &lt;A&gt;'), 2)
                extra['qty'] = 2
                with self.assertRaisesRegex(ValueError, '超过清单'):
                    build.check_materials(self.data)

    def test_duplicate_keys_and_decimal_input(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / 'input.json'
            src.write_text('{"parts":{"A":99,"A":1}}')
            with self.assertRaisesRegex(ValueError, '键重复 A'):
                build.load_data(src)
            src.write_text('{"qty":1.000000000000000001}')
            self.base['unit'] = 'm'
            self.first['A'] = item(build.load_data(src)['qty'], 'm')
            with self.assertRaisesRegex(ValueError, '超过清单'):
                build.check_materials(self.data)


if __name__ == '__main__':
    unittest.main()
