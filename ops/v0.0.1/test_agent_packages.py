"""B6.9 part 4: the agent's apt packages are recorded on the data drive and reinstalled on a new VM."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('agent_packages', Path(__file__).with_name('agent-packages.py'))
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class AgentPackages(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.store = root / 'data/system/apt'
        self.store.mkdir(parents=True)
        self.baseline = root / 'baseline.list'
        self.baseline.write_text('acl\nquota\n')
        self.sources = root / 'etc/apt/sources.list.d'
        self.keyrings = root / 'etc/apt/keyrings'
        self.sources.mkdir(parents=True)
        self.keyrings.mkdir(parents=True)
        self.installed = {'acl', 'quota'}
        self.calls = []
        p.STORE, p.BASELINE = self.store, self.baseline
        p.SOURCES = [('sources.list.d', self.sources), ('keyrings', self.keyrings)]

        def run(args, timeout):
            self.calls.append(args)
            if args[:2] == ['/usr/bin/apt-mark', 'showmanual']:
                return subprocess.CompletedProcess(args, 0, ''.join(x + '\n' for x in sorted(self.installed)).encode(), b'')
            if args[:2] == ['/usr/bin/apt-get', 'install']:
                self.installed.update(a for a in args[2:] if not a.startswith('-') and '=' not in a)
            return subprocess.CompletedProcess(args, 0, b'', b'')
        p.run = run

    def tearDown(self):
        self.dir.cleanup()

    def test_record_keeps_only_what_the_agent_installed_and_its_sources(self):
        self.installed |= {'nginx', 'docker-ce'}
        (self.sources / 'docker.list').write_text('deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable\n')
        (self.keyrings / 'docker.asc').write_text('KEY')
        p.record()
        self.assertEqual((self.store / 'packages.list').read_text(), 'docker-ce\nnginx\n')
        self.assertEqual((self.store / 'sources.list.d/docker.list').read_text().split()[0], 'deb')
        self.assertEqual((self.store / 'keyrings/docker.asc').read_text(), 'KEY')
        # A source the agent removes is removed from the record.
        (self.sources / 'docker.list').unlink()
        p.record()
        self.assertFalse((self.store / 'sources.list.d/docker.list').exists())

    def test_record_does_nothing_without_the_data_drive(self):
        self.store.rmdir()
        p.record()
        self.assertEqual(self.calls, [])

    def test_restore_reinstalls_missing_packages_after_their_sources(self):
        (self.store / 'packages.list').write_text('docker-ce\nnginx\n')
        (self.store / 'sources.list.d').mkdir()
        (self.store / 'sources.list.d/docker.list').write_text('deb x')
        p.restore()
        self.assertEqual((self.sources / 'docker.list').read_text(), 'deb x')
        install = [c for c in self.calls if c[:2] == ['/usr/bin/apt-get', 'install']]
        self.assertEqual(len(install), 1)
        self.assertEqual(install[0][-2:], ['docker-ce', 'nginx'])
        self.assertTrue({'docker-ce', 'nginx'} <= self.installed)

    def test_restore_does_nothing_when_everything_is_installed(self):
        (self.store / 'packages.list').write_text('nginx\n')
        self.installed.add('nginx')
        p.restore()
        self.assertFalse(any(c[:2] == ['/usr/bin/apt-get', 'update'] for c in self.calls))

    def test_a_partial_restore_never_shrinks_the_saved_list(self):
        (self.store / 'packages.list').write_text('gone\nnginx\n')
        recorded = []
        base = p.run
        def run(args, timeout):
            if args[:2] == ['/usr/bin/apt-get', 'install']:
                # The apt hook runs during the install, with the restore's environment.
                recorded.append(p.ENV.get(p.RESTORING))
                if 'gone' in args:
                    return subprocess.CompletedProcess(args, 100, b'', b'')
            return base(args, timeout)
        p.run = run
        p.restore()
        self.assertTrue(all(recorded), 'every install ran marked as a restore')
        p.ENV.pop(p.RESTORING, None)
        # The hook does nothing during a restore.
        import os
        os.environ[p.RESTORING] = '1'
        try:
            p.record()
            self.assertEqual((self.store / 'packages.list').read_text(), 'gone\nnginx\n')
        finally:
            del os.environ[p.RESTORING]
        # What couldn't be reinstalled is pending; a later install by the agent keeps it on the list.
        self.assertEqual((self.store / 'pending.list').read_text(), 'gone 1\n')
        self.installed.add('htop')
        p.record()
        self.assertEqual((self.store / 'packages.list').read_text(), 'gone\nhtop\nnginx\n')

    def test_a_package_that_keeps_failing_is_dropped_after_three_boots_and_only_missing_ones_are_retried(self):
        (self.store / 'packages.list').write_text('gone\nnginx\n')
        self.installed.add('nginx')
        base = p.run
        def run(args, timeout):
            self.assertNotIn('nginx', args, 'an installed package is never reinstalled')
            if args[:2] == ['/usr/bin/apt-mark', 'showmanual']: marks.append(1)
            if args[:2] == ['/usr/bin/apt-get', 'install'] and 'gone' in args:
                return subprocess.CompletedProcess(args, 100, b'', b'')
            return base(args, timeout)
        p.run = run
        marks = []
        p.restore()
        marks_first = len(marks)
        self.assertLessEqual(marks_first, 3, 'apt is asked once, not once per package')
        self.assertEqual((self.store / 'pending.list').read_text(), 'gone 1\n')
        for boot in (2,):
            p.restore()
            self.assertEqual((self.store / 'pending.list').read_text(), f'gone {boot}\n')
        p.restore()
        p.ENV.pop(p.RESTORING, None)
        self.assertFalse((self.store / 'pending.list').exists())
        self.assertEqual((self.store / 'packages.list').read_text(), 'nginx\n')

    def test_restore_never_replaces_a_source_the_image_has(self):
        (self.store / 'packages.list').write_text('nginx\n')
        (self.store / 'sources.list.d').mkdir()
        (self.store / 'sources.list.d/ubuntu.sources').write_text('agent copy')
        (self.sources / 'ubuntu.sources').write_text('image copy')
        p.restore()
        self.assertEqual((self.sources / 'ubuntu.sources').read_text(), 'image copy')


if __name__ == '__main__':
    unittest.main()
