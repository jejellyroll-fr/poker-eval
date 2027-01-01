"""Portable conditional-fold economics and independent dual proofs."""
import copy
import json
import unittest

from research.conditional_fold_plo4 import export_economics as portable


class PortableEconomicsTests(unittest.TestCase):
    def test_pinned_export_and_dual_proofs(self):
        document = json.loads(portable.OUTPUT.read_text())
        self.assertEqual(document, portable.export())
        self.assertTrue(portable.verify(document))
        self.assertEqual(document["witnesses"]["pooled_max"]["value_bb"], "5")
        self.assertEqual(document["witnesses"]["per_board"]["value_bb"], "89/25")

    def test_tampering_is_rejected(self):
        original = json.loads(portable.OUTPUT.read_text())
        for field in ("digest", "weight", "policy", "value", "dual", "board", "missing"):
            document = copy.deepcopy(original)
            if field == "digest":
                document["economics_sha256"] = "0" * 64
            elif field == "weight":
                document["economics"]["rows"][0]["facing_weight"] = "999"
            elif field == "policy":
                document["witnesses"]["pooled_max"]["policy"][0]["probabilities"] = ["0", "0", "0"]
            elif field == "value":
                document["witnesses"]["pooled_min"]["value_bb"] = "0"
            elif field == "dual":
                document["optimality"]["pooled_max"]["multiplier"] = "999"
            elif field == "board":
                document["optimality"]["per_board"].pop()
            else:
                del document["witnesses"]["fixed"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                portable.verify(document)


if __name__ == "__main__":
    unittest.main()
