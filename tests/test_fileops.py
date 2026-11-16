import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pycommander.fileops as fileops
from pycommander.fileops import compact_file_size, copy_items, delete_items, format_size, move_items, recycle_items


class FileOpsTests(unittest.TestCase):
    def test_missing_failure_keeps_typed_codes_but_safe_summary_omits_private_message(self):
        failure=fileops._operation_failure(Path('/PRIVATE_SOURCE'),None,FileNotFoundError(2,'PRIVATE_MESSAGE'))
        data=failure.safe_diagnostic()
        self.assertEqual(data,dict(reason='not_found',error='FileNotFoundError',errno=2))
        self.assertNotIn('PRIVATE',repr(data))
        arbitrary=fileops.OperationFailure(Path('/PRIVATE'),None,'PRIVATE',
            dict(reason='PRIVATE',error='PRIVATE',errno='PRIVATE',shell_code=True,aborted='PRIVATE'))
        self.assertEqual(arbitrary.safe_diagnostic(),dict(reason='operation_error'))

    def test_compact_file_size_rounding_and_units(self):
        for size, expected in ((0, "0 B"), (1023, "1023 B"), (1024, "1 kB"),
                               (1535, "1 kB"), (1536, "2 kB"),
                               (int(2.5 * 1024**2), "3 MB"),
                               (1024**2 - 512, "1 MB"),
                               (1024**3, "1 GB"), (1024**4, "1 TB"),
                               (1024**4 * 12345, "12345 TB")):
            with self.subTest(size=size):
                self.assertEqual(compact_file_size(size), expected)

    def test_copy_move_delete(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source, target, moved = root / "source", root / "target", root / "moved"
            source.mkdir(); target.mkdir(); moved.mkdir()
            item = source / "report.txt"; item.write_text("office", encoding="utf-8")
            copy_items([item], target)
            self.assertEqual((target / item.name).read_text(encoding="utf-8"), "office")
            move_items([target / item.name], moved)
            self.assertFalse((target / item.name).exists())
            delete_items([moved / item.name])
            self.assertFalse((moved / item.name).exists())

    def test_recursive_delete_reports_entry_progress(self):
        with tempfile.TemporaryDirectory() as raw:
            folder = Path(raw) / "large"
            nested = folder / "nested"
            nested.mkdir(parents=True)
            (folder / "one.bin").write_bytes(b"1")
            (nested / "two.bin").write_bytes(b"2")
            updates = []

            result = delete_items([folder], progress=lambda *values: updates.append(values))

            self.assertTrue(result.successful)
            self.assertFalse(folder.exists())
            determinate = [update for update in updates if update[1] > 0]
            self.assertTrue(determinate)
            self.assertEqual(determinate[-1][:2], (4, 4))

    def test_recycle_reports_activity_without_blocking_contract(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            home = root / "home"
            home.mkdir()
            item = root / "report.txt"
            item.write_text("safe", encoding="utf-8")
            updates = []
            with mock.patch.object(fileops.os, "name", "posix"), \
                    mock.patch.object(Path, "home", return_value=home):
                result = recycle_items(
                    [item], progress=lambda *values: updates.append(values))
            self.assertTrue(result.successful)
            self.assertEqual(updates[0][:2], (0, 0))
            self.assertEqual(updates[-1][:2], (1, 1))

    def test_conflict_keep_both_and_skip(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); source = root / "source"; target = root / "target"
            source.mkdir(); target.mkdir()
            item = source / "報告.txt"; item.write_text("new", encoding="utf-8")
            (target / item.name).write_text("old", encoding="utf-8")
            result = copy_items([item], target, lambda _source, _target: "keep_both")
            self.assertEqual(result.completed, [item])
            self.assertEqual((target / "報告.txt").read_text(encoding="utf-8"), "old")
            self.assertEqual((target / "報告 (2).txt").read_text(encoding="utf-8"), "new")
            result = copy_items([item], target, lambda _source, _target: "skip")
            self.assertEqual(result.skipped, [item])

    def test_partial_failure_continues_and_reports_exact_path(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); source = root / "source"; target = root / "target"
            source.mkdir(); target.mkdir()
            missing = source / "missing.txt"
            valid = source / "valid.txt"; valid.write_text("ok", encoding="utf-8")
            result = copy_items([missing, valid], target)
            self.assertEqual(result.completed, [valid])
            self.assertEqual(result.failures[0].source, missing)
            self.assertTrue((target / "valid.txt").exists())

    def test_stop_after_error_marks_remaining_items_skipped(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); source = root / "source"; target = root / "target"
            source.mkdir(); target.mkdir()
            missing = source / "missing.txt"
            waiting = source / "waiting.txt"; waiting.write_text("later", encoding="utf-8")
            result = copy_items([missing, waiting], target, continue_on_error=False)
            self.assertEqual(result.skipped, [waiting])
            self.assertFalse((target / "waiting.txt").exists())

    def test_copy_to_same_folder_never_deletes_source(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); item = root / "keep.txt"; item.write_text("safe", encoding="utf-8")
            result = copy_items([item], root)
            self.assertTrue(result.failures)
            self.assertEqual(item.read_text(encoding="utf-8"), "safe")

    def test_failed_replace_restores_original_target(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); source = root / "source"; target = root / "target"
            source.mkdir(); target.mkdir()
            item = source / "report.txt"; item.write_text("new", encoding="utf-8")
            existing = target / item.name; existing.write_text("old", encoding="utf-8")
            with mock.patch.object(fileops, "_copy_or_move", side_effect=OSError("simulated failure")):
                result = copy_items([item], target, lambda _source, _target: "replace")
            self.assertTrue(result.failures)
            self.assertEqual(existing.read_text(encoding="utf-8"), "old")

    def test_long_non_ascii_path_copy(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); deep = root
            for number in range(10): deep /= f"segment{number:02d}" + "x" * 20
            long_root = root / ("segment00" + "x" * 20)
            try:
                os.makedirs(fileops.filesystem_path(deep))
                item = deep / "年度報告.txt"
                with open(fileops.filesystem_path(item), "w", encoding="utf-8") as output:
                    output.write("office")
                target = root / "target"; target.mkdir()
                result = copy_items([item], target)
                self.assertTrue(result.successful, result.failures)
                self.assertEqual((target / item.name).read_text(encoding="utf-8"), "office")
            finally:
                shutil.rmtree(fileops.filesystem_path(long_root), ignore_errors=True)

    def test_ubuntu_recycle_uses_freedesktop_trash(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            home = root / "home"
            home.mkdir()
            item = root / "report.txt"
            item.write_text("safe", encoding="utf-8")
            with mock.patch.object(fileops.os, "name", "posix"), \
                    mock.patch.object(Path, "home", return_value=home):
                result = recycle_items([item])
            self.assertTrue(result.successful)
            self.assertFalse(item.exists())
            self.assertEqual((home / ".local/share/Trash/files/report.txt").read_text(), "safe")
            info = (home / ".local/share/Trash/info/report.txt.trashinfo").read_text()
            self.assertIn("[Trash Info]", info)
            self.assertIn("DeletionDate=", info)

    def test_unc_path_is_not_treated_as_safely_recyclable(self):
        path = Path(r"\\pfc-invalid-server\missing\report.txt")
        result = recycle_items([path])
        self.assertTrue(result.failures)

    def test_format_size(self):
        self.assertEqual(format_size(1024), "1.0 KB")


if __name__ == "__main__":
    unittest.main()
