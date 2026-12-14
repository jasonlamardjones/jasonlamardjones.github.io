"""Exercise the release scan with synthetic files only, without network access."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CHECKER = Path(__file__).with_name('check-release-surface.py')


class ReleaseSurfaceTest(unittest.TestCase):
    def setUp(self):
        self.staging = tempfile.TemporaryDirectory()
        self.addCleanup(self.staging.cleanup)
        self.root = Path(self.staging.name)
        self.home = self.root / 'index.html'
        self.home.write_text('<h1>Home</h1><a href="https://organizer.example/event">Event</a><script src="main.js"></script>', encoding='utf-8')
        (self.root / 'main.js').write_text('"use strict";\n', encoding='utf-8')
        self.assertEqual(self.check('--record').returncode, 0)

    def check(self, *args):
        return subprocess.run([sys.executable, '-I', CHECKER, self.root, *args], capture_output=True, text=True)

    def test_copy_only_change(self):
        self.home.write_text(self.home.read_text().replace('>Event<', '>Read more<'), encoding='utf-8')
        self.assertEqual(self.check().returncode, 0)

    def test_changed_destination(self):
        self.home.write_text(self.home.read_text().replace('organizer.example', 'unreviewed.example'), encoding='utf-8')
        self.assertEqual(self.check().returncode, 1)

    def test_new_active_markup(self):
        for addition in ('<script src="https://unreviewed.example/extra.js"></script>',
                         '<meta http-equiv="refresh" content="0; url=/other/">',
                         '<a onclick="unknown()">More</a>', '<base href="/elsewhere/">'):
            with self.subTest(addition=addition):
                before = self.home.read_text()
                self.home.write_text(before + addition, encoding='utf-8')
                try:
                    self.assertEqual(self.check().returncode, 1)
                finally:
                    self.home.write_text(before, encoding='utf-8')

    def test_modified_local_script(self):
        (self.root / 'main.js').write_text('/* changed bytes */\n', encoding='utf-8')
        self.assertEqual(self.check().returncode, 1)

    def test_resource_hub_destination(self):
        (self.root / 'resources-data.json').write_text(json.dumps({'resources': [{'url': 'https://unreviewed.example/'}]}), encoding='utf-8')
        self.assertEqual(self.check().returncode, 1)

    def test_inline_json_destination(self):
        self.home.write_text(self.home.read_text() + '<script type="application/json">{"url":"https://unreviewed.example/"}</script>', encoding='utf-8')
        self.assertEqual(self.check().returncode, 1)

    def test_existing_links_swapped(self):
        self.home.write_text('<a href="/first">One</a><a href="/second">Two</a>')
        self.assertEqual(self.check('--record').returncode, 0)
        self.home.write_text('<a href="/second">One</a><a href="/first">Two</a>')
        self.assertEqual(self.check().returncode, 1)

    def test_duplicate_script(self):
        self.home.write_text(self.home.read_text() + '<script src="main.js"></script>')
        self.assertEqual(self.check().returncode, 1)

    def test_resource_reassignment(self):
        data = self.root / 'resources-data.json'
        rows = [{'id': 'A', 'url': 'https://one.example'}, {'id': 'B', 'url': 'https://two.example'}]
        data.write_text(json.dumps(rows))
        self.assertEqual(self.check('--record').returncode, 0)
        rows[0]['id'], rows[1]['id'] = 'B', 'A'
        data.write_text(json.dumps(rows))
        self.assertEqual(self.check().returncode, 1)

    def test_manifest_refresh_does_not_hide_review_diff(self):
        with tempfile.TemporaryDirectory() as baseline:
            shutil.copytree(self.root, baseline, dirs_exist_ok=True)
            self.home.write_text(self.home.read_text().replace('organizer.example', 'updated.example'), encoding='utf-8')
            self.assertEqual(self.check('--record').returncode, 0)
            result = self.check('--baseline', baseline)
            self.assertEqual(result.returncode, 0)
            changes = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('[')]
            self.assertEqual(changes, [
                ['-', 'index.html', 'a:href[0] "https://organizer.example/event"'],
                ['+', 'index.html', 'a:href[0] "https://updated.example/event"'],
            ])


if __name__ == '__main__':
    unittest.main()
