"""A command-line run must not leave a bytecode cache inside the installed skill."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
# The caller's own switches must not hide what the scripts do by themselves.
ENV = {key: value for key, value in os.environ.items()
       if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
# Each of these imports a sibling module, which is what makes Python write a cache.
COMMANDS = {
    'harness.py': ['status'],
    'continuity.py': ['show'],
    'task_packet.py': ['validate', '--packet', '.vibe-flow/handoffs/T1.json'],
}

class BytecodeCacheTests(unittest.TestCase):
    def test_entry_scripts_leave_no_pycache_beside_themselves(self):
        for name, command in COMMANDS.items():
            with self.subTest(script=name), tempfile.TemporaryDirectory(prefix='vibe-bytecode-') as tmp:
                scripts = Path(tmp) / 'scripts'
                shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns('__pycache__'))
                project = Path(tmp) / 'project'
                project.mkdir()
                result = subprocess.run(
                    [sys.executable, str(scripts / name), '--project', str(project), *command],
                    capture_output=True, env=ENV)
                self.assertNotIn(b'Traceback', result.stderr, result.stderr.decode('utf-8', 'replace'))
                self.assertTrue(result.stdout.strip(), 'the script printed no JSON')
                self.assertEqual(sorted(path.name for path in scripts.iterdir()),
                                 sorted(path.name for path in SCRIPTS.iterdir() if path.name != '__pycache__'))

if __name__ == '__main__':
    unittest.main()
