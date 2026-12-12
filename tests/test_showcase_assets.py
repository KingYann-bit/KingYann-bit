import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHOWCASE_ASSETS = (
    "intro.svg",
    "projects.svg",
    "card-network.svg",
    "card-lab.svg",
    "card-catalog.svg",
    "card-usb.svg",
    "card-activity.svg",
    "card-bot.svg",
    "capabilities.svg",
    "roadmap-2026.svg",
)


class ShowcaseAssetTests(unittest.TestCase):
    def test_readme_assets_are_valid_accessible_animated_svgs(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        for filename in SHOWCASE_ASSETS:
            with self.subTest(filename=filename):
                root = ET.parse(ROOT / "assets" / filename).getroot()
                styles = root.findall(".//{http://www.w3.org/2000/svg}style")
                style_text = "".join(style.text or "" for style in styles)

                self.assertEqual(root.get("role"), "img")
                self.assertTrue(root.get("aria-label"))
                self.assertIn("prefers-reduced-motion:reduce", style_text)
                self.assertIn(f"./assets/{filename}", readme)


if __name__ == "__main__":
    unittest.main()
