"""Targeted checks for standalone manuals and old project inputs."""
import unittest

import build


class HandbookTests(unittest.TestCase):
    def setUp(self):
        self.root = build.HERE.parent / 'examples'
        self.data = build.load_data(self.root / 'stand.json')
        self.first = self.data['steps'][0]

    def test_standalone(self):
        build.review(self.data)
        html = build.build(self.data, self.root)
        self.assertLess(html.index('id="am-cover"'), html.index('id="am1"'))
        self.assertEqual(html.count('class="am-pair"'), 2)
        self.assertIn(self.first['recover'], html)
        self.assertIn(self.data['overview']['finish'], html)

    def test_chat_and_purchase_notes(self):
        self.first['title'] = '这种插头可以用吗？'
        self.data['parts']['A']['use'] = '截图含十只'
        self.first['warning'] = '未完成 O-42 时转交 R7 手册。'
        with self.assertRaises(ValueError) as error:
            build.review(self.data)
        for location in ('steps[1].title', 'parts.A.use', 'steps[1].warning'):
            self.assertIn(location, str(error.exception))

    def test_real_part_number(self):
        self.data['parts']['D-42'] = self.data['parts'].pop('A')
        for step in self.data['steps']:
            step['parts']['D-42'] = step['parts'].pop('A')
        self.first['title'] = '将立柱插入 D-42'
        build.review(self.data)

    def test_bad_handoff(self):
        self.first.update(before='先完成第 2 步', recover=' ')
        with self.assertRaisesRegex(ValueError, 'recover'):
            build.review(self.data)
        self.first['recover'] = '取下底座，清洁孔口。'
        with self.assertRaisesRegex(ValueError, '起点'):
            build.review(self.data)

    def test_motion_needs_a_reference(self):
        for offset in ([0, 0, 0], [1, 0, 0]):
            for obj in self.first['scene']:
                obj['offset'] = offset
            with self.assertRaisesRegex(ValueError, '固定参照'):
                build.review(self.data)

    def test_photo_exception(self):
        self.first.pop('scene')
        self.first['figure'] = 'mount.png'
        with self.assertRaisesRegex(ValueError, 'figureReason'):
            build.review(self.data)
        self.first['figureReason'] = '只有接口照片，按定位键对齐。'
        build.review(self.data)

    def test_legacy_preview(self):
        self.data.pop('overview')
        for step in self.data['steps']:
            for key in ('before', 'type', 'recover', 'caption'):
                step.pop(key)
        self.assertIn('id="am1"', build.build(self.data, self.root))
        with self.assertRaisesRegex(ValueError, '成品总览'):
            build.review(self.data)

    def test_socket_hides_inserted_shaft(self):
        scene = self.first['scene']
        models = [build.mesh(obj) for obj in build.seated(scene)]
        shaft = models[-1]
        self.assertEqual(min(v[1] for v in build.visible_vertices(shaft, models)), 10)
        self.assertEqual(min(v[1] for v in shaft['vertices']), 4)
        with self.assertRaisesRegex(ValueError, 'bore'):
            build.mesh(dict(scene[1], bore=30))
