"""Slice C demo checks: files exist, self-contained, honestly labelled."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web" / "index.html"
INDEX = ROOT / "index.html"


class TestDemo(unittest.TestCase):
    def test_files_exist(self):
        self.assertTrue(WEB.is_file(), "web/index.html missing")
        self.assertTrue(INDEX.is_file(), "root index.html missing")

    def test_root_redirects_to_web(self):
        html = INDEX.read_text(encoding="utf-8")
        self.assertIn("web/", html)

    def test_no_external_resources(self):
        for path in (WEB, INDEX):
            html = path.read_text(encoding="utf-8")
            self.assertNotRegex(html, r"https?://", f"external URL in {path}")
            self.assertNotRegex(html, r'(?:src|href)\s*=\s*["\']//', f"protocol-relative URL in {path}")
            self.assertNotRegex(html, r"@import|url\(\s*['\"]?https?", f"external CSS in {path}")

    def test_simulation_label_present(self):
        html = WEB.read_text(encoding="utf-8").lower()
        self.assertIn("simulation", html)

    def test_required_features_present(self):
        html = WEB.read_text(encoding="utf-8")
        for needle in (
            "contam",            # contamination control
            "stir",              # stir control
            "prefers-reduced-motion",
            "keydown",           # keyboard support
            "loading",           # loading state
            "bubble",            # fermenting jars
            "spoil",             # spoilage visible
            "fresh",             # fresh-vs-fermented readout
        ):
            self.assertIn(needle, html, f"missing feature marker: {needle}")

    def test_no_external_script_or_style_tags(self):
        html = WEB.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"<script[^>]+\bsrc\s*=", html))
        self.assertIsNone(re.search(r"<link[^>]+\bhref\s*=\s*[\"'](?!web/)", html))


if __name__ == "__main__":
    unittest.main()
