"""Detailed-mode regressions without starting a browser."""
import unittest

import build


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.base = build.HERE.parent / 'examples'
        self.data = build.load_data(self.base / 'rack.json')
        self.fit = self.data['steps'][1]['view']

    def test_coverage(self):
        build.review(self.data)
        html = build.build(self.data, self.base, checking=True)
        self.assertEqual(html.count('data-frame="'), 23)
        self.assertEqual(html.count('data-expected="'), 24)
        self.assertEqual(html.count('class="am-record"'), 3)
        self.assertIn('data:image/svg+xml', html)

    def test_preview_not_produced_without_library(self):
        with self.assertRaisesRegex(ValueError, '--three'):
            build.build(self.data, self.base)

    def test_detailed_legacy_bypass(self):
        del self.data['overview']
        with self.assertRaisesRegex(ValueError, '成品总览'):
            build.build(self.data, self.base, self.base)

    def test_components(self):
        self.data['components']['fixture'] = self.fit['objects']
        self.fit['objects'] = [{'use':'fixture'}]
        build.review(self.data)
        self.data['components']['fixture'][0]['offset'] = [0,1,0]
        with self.assertRaisesRegex(ValueError, '固定参照'):
            build.review(self.data)

    def test_cycles_and_unknown_parts(self):
        self.data['components']['loop'] = [{'use':'loop'}]
        for key in ('loop', 'missing'):
            self.fit['objects'] = [{'use':key}]
            with self.assertRaisesRegex(ValueError, '组件'):
                build.review(self.data)

    def test_print_pose_and_arrows(self):
        self.fit['printPose'] = 10
        with self.assertRaisesRegex(ValueError, 'printPose'):
            build.review(self.data)
        self.fit['printPose'] = 1
        self.fit['arrows'] = [[[1,2,3]]]
        with self.assertRaisesRegex(ValueError, '箭头'):
            build.review(self.data)

    def test_record_point_must_be_unique(self):
        self.data['steps'][9]['record']['rows'][0] = 'N1'
        with self.assertRaisesRegex(ValueError, '重复'):
            build.review(self.data)

    def test_first_piece(self):
        html=build.build(self.data,self.base,checking=True)
        self.assertEqual(html.count('01　首件就位'),2)
        view=self.data['steps'][3]['view']
        view['marks'][1]['order']=5
        with self.assertRaisesRegex(ValueError,'order'):
            build.review(self.data)
        view['marks'][1]['order']=2
        view['arrows'].pop()
        with self.assertRaisesRegex(ValueError,'箭头'):
            build.review(self.data)

    def test_label_with_quotes(self):
        self.data['steps'][8]['record']['rows'][0]='N1"<a>'
        html=build.build(self.data,self.base,checking=True)
        self.assertIn('data-expected="N1&quot;&lt;a&gt;"',html)
