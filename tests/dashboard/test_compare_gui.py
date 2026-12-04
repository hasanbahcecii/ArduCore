import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from test_acceptance_batch import completed
from report_compare import show_comparison


@unittest.skipUnless(os.environ.get("DISPLAY") and os.environ.get("ARDUCORE_SOFTWARE_DISPLAY") == "1", "Requires isolated software display")
class ComparisonGuiTests(unittest.TestCase):
    def test_comparison_opens_read_only(self):
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as folder:
                report = completed(Path(folder)).directory / "report.json"
                with mock.patch("tkinter.filedialog.askopenfilename", side_effect=[str(report), str(report)]):
                    window = show_comparison(root)
                root.update()
                self.assertTrue(window.winfo_exists())
                self.assertEqual(window.title(), "Kabul raporu karsilastirma")
                window.destroy()
        finally:
            root.destroy()
