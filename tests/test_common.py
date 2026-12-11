import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class CommonFinishTests(unittest.TestCase):
    def test_finish_writes_reports_and_appends_step_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"
            summary_path = root / "step-summary.md"
            summary_path.write_text("existing summary\n")

            with patch.dict(os.environ, {
                "OUT_DIR": str(out_dir),
                "GITHUB_STEP_SUMMARY": str(summary_path),
                "TASK": "check reports",
                "WORKER": "2",
                "SHARD_TARGETS": "alpha, beta",
            }):
                module_name = "common_under_test"
                spec = importlib.util.spec_from_file_location(
                    module_name, Path(__file__).resolve().parents[1] / "scripts" / "common.py"
                )
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                try:
                    spec.loader.exec_module(module)
                    module.finish("QA", "Test report", ["- passed"], [{"ok": True}])
                finally:
                    sys.modules.pop(module_name, None)

            markdown = (out_dir / "result.md").read_text()
            self.assertIn("# Test report — worker 2", markdown)
            self.assertIn("**Task:** check reports", markdown)
            self.assertIn("**Targets:** alpha, beta", markdown)
            self.assertIn("- passed", markdown)

            data = json.loads((out_dir / "result.json").read_text())
            self.assertEqual(data, {
                "department": "QA",
                "worker": "2",
                "task": "check reports",
                "targets": ["alpha", "beta"],
                "results": [{"ok": True}],
            })
            self.assertEqual(summary_path.read_text(), "existing summary\n" + markdown[:60000])


if __name__ == "__main__":
    unittest.main()
