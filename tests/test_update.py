"""Offline ZIP installer and rollback tests; use temporary roots only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import pines_update as up


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "apps" / "pines"
        self.project = Path(__file__).resolve().parents[1]

    def release(self, version, *, omit=(), extra=(), replace=None):
        path = self.base / f"pines-v{version}.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for source in (self.project / "pines").glob("*.py"):
                if source.name in omit:
                    continue
                data = source.read_bytes()
                if source.name == "__init__.py":
                    import re
                    data = re.sub(rb'__version__ = "[0-9.]+"',
                                  f'__version__ = "{version}"'.encode(), data)
                if replace and source.name in replace:
                    data = replace[source.name]
                archive.writestr("pines/pines/" + source.name, data)
            archive.write(self.project / "pyproject.toml", "pines/pyproject.toml")
            archive.writestr("pines/examples/physics.txt", f"Example {version}\n")
            for name, data in extra:
                archive.writestr(name, data)
        return path

    def install(self, version):
        return up.install(self.root, self.release(version))

    def versions(self):
        return (up.installed_version(self.root / up.CURRENT),
                up.installed_version(self.root / up.PREVIOUS))

    def test_initial_install_and_actual_cli(self):
        self.install("0.4.9")
        self.assertEqual(self.versions(), ("0.4.9", None))
        self.assertTrue((self.root / up.HELPER).is_file())
        result = subprocess.run([sys.executable, str(self.root / up.CURRENT), "--version"],
                                capture_output=True, text=True, check=True, timeout=30)
        self.assertEqual(result.stdout.strip(), "pines 0.4.9")

    def test_update_preserves_all_existing_notes_and_examples(self):
        self.install("0.4.9")
        notes = self.root / "my notes.txt"
        notes.write_bytes(b"my notes\n\t[[Physics]]\n")
        example = self.root / "examples" / "physics.txt"
        example.write_bytes(b"edited example\n")
        search = self.root / ".pines-searches.json"
        search.write_bytes(b'{"a":"test"}')
        legacy = self.root / "pines" / "old-notes.txt"
        legacy.parent.mkdir()
        legacy.write_bytes(b"legacy")
        self.install("0.4.10")
        self.assertEqual(self.versions(), ("0.4.10", "0.4.9"))
        self.assertEqual(notes.read_bytes(), b"my notes\n\t[[Physics]]\n")
        self.assertEqual(example.read_bytes(), b"edited example\n")
        self.assertEqual(search.read_bytes(), b'{"a":"test"}')
        self.assertEqual(legacy.read_bytes(), b"legacy")

    def test_rollback_is_reversible_and_only_one_previous_version(self):
        for version in ("0.4.8", "0.4.9", "0.4.10"):
            self.install(version)
        self.assertEqual(self.versions(), ("0.4.10", "0.4.9"))
        up.rollback(self.root)
        self.assertEqual(self.versions(), ("0.4.9", "0.4.10"))
        up.rollback(self.root)
        self.assertEqual(self.versions(), ("0.4.10", "0.4.9"))
        self.assertEqual(len(list(self.root.glob("*.pyz"))), 2)

    def test_same_version_does_not_rotate_backup(self):
        self.install("0.4.9")
        self.install("0.4.10")
        current = (self.root / up.CURRENT).read_bytes()
        self.install("0.4.10")
        self.assertEqual(self.versions(), ("0.4.10", "0.4.9"))
        self.assertEqual((self.root / up.CURRENT).read_bytes(), current)

    def test_downgrade_refused(self):
        self.install("0.4.10")
        with self.assertRaises(up.UpdateError):
            self.install("0.4.9")
        self.assertEqual(self.versions(), ("0.4.10", None))

    def test_invalid_archive_preserves_current(self):
        self.install("0.4.9")
        broken = self.base / "broken.zip"
        broken.write_bytes(b"not a zip")
        with self.assertRaises(zipfile.BadZipFile):
            up.install(self.root, broken)
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_missing_required_module_refused(self):
        self.install("0.4.9")
        with self.assertRaises(up.UpdateError):
            up.install(self.root, self.release("0.4.10", omit=("model.py",)))
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_invalid_module_refused(self):
        self.install("0.4.9")
        with self.assertRaises(SyntaxError):
            up.install(self.root, self.release("0.4.10", replace={"model.py": b"def :"}))
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_valid_python_but_failed_startup_refused(self):
        self.install("0.4.9")
        with self.assertRaises(up.UpdateError):
            up.install(self.root, self.release("0.4.10", replace={"model.py": b"raise RuntimeError('broken')"}))
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_zip_path_traversal_refused(self):
        with self.assertRaises(up.UpdateError):
            up.install(self.root, self.release("0.4.10", extra=(("../notes.txt", b"bad"),)))
        self.assertFalse(self.root.exists())

    def test_case_colliding_zip_members_refused(self):
        with self.assertRaises(up.UpdateError):
            up.install(self.root, self.release("0.4.10", extra=(("pines/pines/MODEL.py", b"bad"),)))
        self.assertFalse(self.root.exists())

    def test_unknown_existing_application_refused(self):
        self.root.mkdir(parents=True)
        target = self.root / up.CURRENT
        target.write_bytes(b"unrelated data")
        with self.assertRaises(up.UpdateError):
            self.install("0.4.10")
        self.assertEqual(target.read_bytes(), b"unrelated data")

    def test_unrelated_backup_refused(self):
        self.install("0.4.9")
        target = self.root / up.PREVIOUS
        target.write_bytes(b"unrelated data")
        with self.assertRaises(up.UpdateError):
            self.install("0.4.10")
        self.assertEqual(target.read_bytes(), b"unrelated data")

    def test_no_rollback_before_first_update(self):
        self.install("0.4.9")
        with self.assertRaises(up.UpdateError):
            up.rollback(self.root)
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_failed_replace_preserves_current_and_previous(self):
        self.install("0.4.8")
        self.install("0.4.9")
        original_replace = os.replace

        def fail_current(src, dst):
            if Path(dst) == self.root / up.CURRENT:
                raise PermissionError("simulated Windows locked file")
            return original_replace(src, dst)

        with patch.object(up.os, "replace", side_effect=fail_current):
            with self.assertRaises(PermissionError):
                self.install("0.4.10")
        self.assertEqual(self.versions(), ("0.4.9", "0.4.8"))
        self.assertFalse((self.root / ".pines-update.lock").exists())
        self.assertEqual(list(self.root.glob(".pines-update-*.tmp")), [])

    def test_failed_replace_first_upgrade_does_not_create_backup(self):
        self.install("0.4.9")
        original_replace = os.replace

        def fail_current(src, dst):
            if Path(dst) == self.root / up.CURRENT:
                raise PermissionError("locked")
            return original_replace(src, dst)

        with patch.object(up.os, "replace", side_effect=fail_current):
            with self.assertRaises(PermissionError):
                self.install("0.4.10")
        self.assertEqual(self.versions(), ("0.4.9", None))

    def test_concurrent_updater_refused(self):
        self.root.mkdir(parents=True)
        lock = self.root / ".pines-update.lock"
        lock.write_text("1234\n")
        with self.assertRaises(up.UpdateError):
            self.install("0.4.10")
        self.assertEqual(lock.read_text(), "1234\n")

    def test_existing_helper_is_never_overwritten(self):
        self.root.mkdir(parents=True)
        helper = self.root / up.HELPER
        helper.write_bytes(b"user-owned file")
        self.install("0.4.10")
        self.assertEqual(helper.read_bytes(), b"user-owned file")

    def test_status_uninstalled_is_read_only(self):
        self.assertIn("not installed", up.status(self.root))
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
