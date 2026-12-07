import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from baf.course_tasks import TASKS, materialize
from baf.report import check_complete
from baf.runner import BAF_ROOT, task_directories, task_fingerprint


class CourseCatalogTests(unittest.TestCase):
    def test_complete_catalog_and_fingerprints(self):
        catalog = json.loads((BAF_ROOT / "catalog.yaml").read_text())
        self.assertEqual(set(catalog["course"]),
                         {f"B{group}.{level}" for group in range(1, 9) for level in range(1, 4)}
                         | {"C1", "C2", "C3"})
        self.assertEqual(len(catalog["own"]), 12)
        self.assertEqual(len(task_directories("quality", "local")), 21)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            materialize(root / "course")
            materialize(root / "copy")
            tasks = task_directories("quality", generated_root=root)
            self.assertEqual(len({task.name for task in tasks}), 39)
            for task in tasks:
                metadata = json.loads((task / "task.yaml").read_text())
                self.assertEqual(metadata["id"], task.name)
                compile((task / "check.py").read_text(), str(task / "check.py"), "exec")
                if task.name in TASKS:
                    self.assertEqual(task_fingerprint(task), task_fingerprint(root / "copy" / task.name))
                    self.assertNotIn("check.py", TASKS[task.name].fixtures)
            self.assertEqual(len(TASKS["B2.2-db-url"].fixtures), 200)
            prices = (root / "course/B4.3-cp1251-csv/fixture/prices.csv").read_bytes()
            self.assertIn("Товар X;710", prices.decode("cp1251"))
            self.assertEqual(prices.count(b"\r\n"), prices.count(b"\n"))

    def test_complete_report_rejects_duplicates_and_mismatched_tasks(self):
        first = {"repeat": 1, "task_sha256": "same"}
        second = {"repeat": 2, "task_sha256": "same"}
        pairs = {("one",): {"task": [first, second]}, ("two",): {"task": [first, second]}}
        check_complete(pairs, ["task"], 2)
        pairs[("two",)] = {"task": [first, first]}
        with self.assertRaisesRegex(ValueError, "1 missing"):
            check_complete(pairs, ["task"], 2)
        pairs[("two",)] = {"task": [first, dict(second, task_sha256="different")]}
        with self.assertRaisesRegex(ValueError, "changed for: task"):
            check_complete(pairs, ["task"], 2)


if __name__ == "__main__":
    unittest.main()
