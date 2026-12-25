import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gutter_audit.sarif import result_for


class SarifLocationContract(unittest.TestCase):
    def test_malformed_source_locations_rejected(self):
        for lines in ([], [0], [-1], [True], ["2"], [2,0], "2"):
            with self.subTest(lines=lines),self.assertRaisesRegex(ValueError,"source lines"):
                result_for("manual.xml",{"code":"missing-target","target":"x","lines":lines})
            with self.subTest(lines=lines),self.assertRaisesRegex(ValueError,"source lines"):
                result_for("old.xml",{"code":"missing-target","target":"x","lines":lines},state="absent")

    def test_same_line_duplicate_declarations_retain_all_locations(self):
        value=result_for("manual.xml",{"code":"duplicate-anchor","target":"x","lines":[2,2]})
        self.assertEqual(value["locations"][0]["physicalLocation"]["region"]["startLine"],2)
        self.assertEqual(value["relatedLocations"][0]["physicalLocation"]["region"]["startLine"],2)
        resolved=result_for("old.xml",{"code":"duplicate-anchor","target":"x","lines":[2,2]},state="absent")
        self.assertNotIn("locations",resolved)
        self.assertEqual(resolved["properties"]["gutterBaselineSource"]["lines"],[2,2])
