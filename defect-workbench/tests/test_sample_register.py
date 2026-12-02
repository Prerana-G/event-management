import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sample_register import create_register
from workbench.register import read_register


class SampleRegisterTests(unittest.TestCase):
    def test_offline_sample_is_readable_and_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo" / "register.xlsx"
            create_register(path)
            with patch.dict(os.environ, {"DEFECT_REGISTER_PATH": str(path)}, clear=True):
                register = read_register()
            self.assertEqual(register["source"], "Local workbook snapshot")
            self.assertEqual([row["id"] for row in register["defects"]], ["DEMO-001"])
            self.assertTrue(all(register["defects"][0].values()))
            content = path.read_bytes()
            with self.assertRaises(FileExistsError):
                create_register(path)
            self.assertEqual(path.read_bytes(), content)
