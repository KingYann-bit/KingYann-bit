import unittest
import xml.etree.ElementTree as ET
from collections import Counter

from scripts.update_hero import CFG, render_profile


class ProfileAnimationTests(unittest.TestCase):
    def test_profile_includes_project_motion_and_reduced_motion_fallback(self):
        stages = [
            (name, label, "run" if name == "BUILD" else "done", "")
            for name, label in CFG["stage_labels"].items()
        ]

        svg = render_profile(stages, [], Counter(), 0, True, [])
        root = ET.fromstring(svg)
        style = root.find("{http://www.w3.org/2000/svg}defs/{http://www.w3.org/2000/svg}style")
        classes = {
            class_name
            for element in root.iter()
            for class_name in element.get("class", "").split()
        }

        self.assertIn(".card", style.text)
        self.assertIn("@media(prefers-reduced-motion:reduce)", style.text)
        self.assertTrue({"card", "flow", "scan"}.issubset(classes))


if __name__ == "__main__":
    unittest.main()
