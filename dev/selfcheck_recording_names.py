"""Offline template and collision checks for ordinary recording exports."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ddm.recording_names import preview_name, recording_path, template_fields, toggle_field


class RecordingNameTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def reserve(self, template, **overrides):
        args = dict(name='主播', room_id='123', title='游戏', seq=2, extension='mp4',
                    started_at=datetime(2026, 12, 18, 21, 30, 1).timestamp())
        return recording_path(self.folder, template, **(args | overrides))

    def test_preview_and_export_use_the_same_template(self):
        template = r'{{ Name }}\{{roomid}}/{{ title }}/{{date}} {{time}}-{{seq}}'
        movie = self.reserve(template)
        self.assertEqual(movie.relative_to(self.folder).as_posix(), '主播/123/游戏/2026-12-18 21-30-01-2.mp4')
        self.assertEqual(movie.stat().st_size, 0)
        self.assertTrue(preview_name(template, 'mkv').endswith('-1.mkv'))
        self.assertTrue(preview_name('').endswith('.mp4'))

    def test_field_buttons_keep_click_order_and_remove_empty_folders(self):
        template = ''
        for key in ('date', 'name', 'title'):
            template = toggle_field(template, key)
        self.assertEqual(template_fields(template), ['date', 'name', 'title'])
        self.assertEqual(toggle_field(template, 'name'), '{{date}} {{title}}')
        self.assertEqual(toggle_field('{{name}}/{{date}}/{{title}}', 'date', folder=True), '{{name}}/{{title}}')
        self.assertEqual(toggle_field('{{name}}/{{title}}', 'title'), '{{name}}/{{default}}')
        self.assertEqual(toggle_field('{{name}}', 'name'), '')
        self.assertEqual(toggle_field(r'{{ Name }}\节目-{{title}}', 'name', folder=True), '节目-{{title}}')
        self.assertEqual(toggle_field('节目-{{title}}', 'title'), '节目')
        self.assertEqual(toggle_field('节目/', 'title'), '节目/{{title}}')

    def test_folders_and_filename_are_independent_and_can_share_fields(self):
        template = toggle_field('', 'name', folder=True)
        self.assertEqual(template, '{{name}}/{{default}}')
        self.assertEqual(preview_name(template), '主播名/' + preview_name(''))
        self.assertEqual(toggle_field(template, 'name', folder=True), '')
        movie = self.reserve(template)
        self.assertEqual(movie.parent, self.folder / '主播')
        self.assertRegex(movie.name, r'^主播_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_\d{9}\.mp4$')
        template = toggle_field(template, 'name')
        self.assertEqual(template, '{{name}}/{{name}}')
        self.assertEqual(toggle_field(template, 'name', folder=True), '{{name}}')
        for key in ('date', 'roomid'):
            template = toggle_field(template, key, folder=True)
        self.assertEqual(toggle_field(template, 'title', folder=True), template)
        self.assertEqual(self.reserve(template).relative_to(self.folder).as_posix(), '主播/2026-12-18/123/主播.mp4')
        custom = '直播-{{name}}/节目/{{name}}-{{seq}}'
        self.assertEqual(toggle_field(custom, 'name', folder=True), '直播/节目/{{name}}-{{seq}}')
        self.assertEqual(toggle_field(custom, 'name'), '直播-{{name}}/节目/{{seq}}')

    def test_room_metadata_cannot_create_directories_or_devices(self):
        movie = self.reserve('{{name}}/{{title}}', name='NUL.txt', title=r'..\{{name}}/a:b?*')
        self.assertEqual(movie.parent, self.folder / '_NUL.txt')
        self.assertEqual(movie.name, '_{{name}}_a_b__.mp4')
        self.assertEqual(self.reserve('{{title}}', title='CON').name, '_CON.mp4')
        self.assertEqual(self.reserve('{{title}}', title='').name, '直播.mp4')
        self.assertFalse(self.reserve('{{title}}', title='a' * 79 + '.xx').stem.endswith('.'))

    def test_invalid_template_cannot_create_files(self):
        for template in ('/x', r'C:\x', 'C:x', r'\\server\share\x', 'a/../b', 'a/./b',
                         'a//b', 'a/', 'a/b/c/d/e', '{{unknown}}', '{{name}', '{name}',
                         '../{{default}}', '{{default}}/file', 'a/b/c/d/{{default}}'):
            with self.subTest(template=template), self.assertRaises(ValueError):
                preview_name(template)
            with self.subTest(template=template), self.assertRaises(ValueError):
                self.reserve(template)
        with self.assertRaises(ValueError):
            self.reserve('ok', extension='../x')
        self.assertFalse(list(self.folder.iterdir()))

    def test_linked_folder_is_rejected_before_creating_descendants(self):
        with patch.object(Path, 'is_junction', return_value=True), self.assertRaises(ValueError):
            self.reserve('linked/nested/file')
        self.assertFalse(list(self.folder.iterdir()))

    def test_collisions_preserve_existing_sidecars(self):
        files = ['x.concat.txt', 'x_2.ffmpeg.log', 'x_3.xml', 'x_4.mp4', 'x_5.mkv',
                 'x_6.cover_path.png', 'x_7.avatar_path.png', 'x_8.mp4.recording.json']
        for name in files:
            (self.folder / name).write_bytes(b'keep')
        self.assertEqual(self.reserve('x').name, 'x_9.mp4')
        self.assertEqual({p.name for p in self.folder.iterdir()}, {*files, 'x_9.mp4'})
        for name in files:
            self.assertEqual((self.folder / name).read_bytes(), b'keep')

    def test_concurrent_exports_reserve_distinct_targets(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(self.reserve, ['{{name}}/a'] * 8))
        self.assertEqual({p.name for p in paths}, {'a.mp4', *(f'a_{i}.mp4' for i in range(2, 9))})


if __name__ == '__main__':
    unittest.main()
