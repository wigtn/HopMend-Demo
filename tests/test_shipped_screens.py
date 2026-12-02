"""The built screens ship in demo/dist, so `pip install -e '.[demo]'` and `hopmend` serve them without Node (public README, Quickstart).

Checks that index.html and every chunk it loads are present, that no shipped file is left unreferenced, and that the server's default lookup
finds demo/dist from the repository folder. Rebuilding the screens (README, "Optional: rebuild the screens") must keep these true.
"""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

from edgeprobation.hopmend import serve

REPO = Path(__file__).resolve().parents[1]
DIST = REPO / "demo" / "dist"
REF = re.compile(r'"(?:\./|/?assets/)([A-Za-z0-9._-]+\.(?:js|css))"')


class ShippedScreensTest(unittest.TestCase):
    def test_index_and_every_referenced_asset_are_present(self):
        index = (DIST / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="root"', index)
        refs = set(REF.findall(index))
        self.assertTrue(refs, "index.html loads no asset")
        for js in sorted((DIST / "assets").glob("*.js")):
            refs |= set(REF.findall(js.read_text(encoding="utf-8")))
        shipped = {p.name for p in (DIST / "assets").iterdir() if p.is_file()}
        self.assertEqual(sorted(refs - shipped), [], "a referenced asset is missing from demo/dist/assets")
        self.assertEqual(sorted(shipped - refs), [], "a shipped asset is referenced by nothing")

    def test_the_server_finds_the_shipped_screens_from_the_repository_folder(self):
        if (serve.PACKAGED_STATIC / "index.html").is_file():
            self.skipTest("an installed package build takes precedence over demo/dist")
        old = Path.cwd()
        try:
            os.chdir(REPO)
            found = serve._default_static(None)
        finally:
            os.chdir(old)
        self.assertIsNotNone(found)
        self.assertEqual((REPO / found).resolve(), DIST.resolve())


if __name__ == "__main__":
    unittest.main()
