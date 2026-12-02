import shutil
import tempfile
import unittest
from pathlib import Path

from workbench.mock_profile import REVISION, TAG, WORKBENCH
from workbench.prepare_mock import FILES, git, prepare


class PrepareMockTests(unittest.TestCase):
    def test_fresh_demo_and_repeated_setup_preserve_local_work(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            checkout = root / "demo" / "service-request-console"
            template = WORKBENCH.parent / "service-request-console"
            prepare(template, checkout)
            self.assertEqual(git(checkout, "rev-parse", TAG), REVISION)
            self.assertEqual(git(checkout, "status", "--porcelain"), "")
            self.assertEqual(git(checkout, "remote"), "")
            self.assertEqual(set(git(checkout, "ls-files").splitlines()), set(FILES))
            git(checkout, "switch", "--quiet", "-c", "my-review")
            (checkout / "README.md").write_text("Uncommitted review")
            prepare(template, checkout)
            self.assertEqual(git(checkout, "branch", "--show-current"), "my-review")
            self.assertEqual((checkout / "README.md").read_text(), "Uncommitted review")

    def test_changed_template_or_unrelated_destination_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            template, checkout = root / "template", root / "checkout"
            for name in FILES:
                (template / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(WORKBENCH.parent / "service-request-console" / name, template / name)
            (template / "README.md").write_text("Changed template")
            with self.assertRaisesRegex(ValueError, "does not match"):
                prepare(template, checkout)
            self.assertFalse(checkout.exists())
            checkout.mkdir()
            marker = checkout / "notes"
            marker.write_text("keep")
            with self.assertRaisesRegex(ValueError, "already exists"):
                prepare(template, checkout)
            self.assertEqual(marker.read_text(), "keep")
