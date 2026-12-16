"""python -m unittest discover -s tests   (from dashboard/worker)"""
import unittest

from pmd.items import Matcher, parse_details, stock_months


class Items(unittest.TestCase):
    def test_lines(self):
        d = ("CONTACT BAND SIZE 12X2X840MM - 10 NOS @ Rs 2,790\nFREIGHT - Rs 1,000\nSERVICE CHARGES - 1 NOS @ Rs 500\n"
             "PUMP (SM2000007) - 2 NOS @ Rs 99.50\nAIR CYLINDER - 7 NOS\n(CABLEMECH; IGST 18% EXTRA)")
        r = parse_details(d)
        self.assertEqual([(x["name"], x["qty"], x["um"], x["rate"], x["code"]) for x in r], [
            ("CONTACT BAND SIZE 12X2X840MM", 10, "NOS", 2790, ""), ("PUMP (SM2000007)", 2, "NOS", 99.5, "SM2000007"),
            ("AIR CYLINDER", 7, "NOS", None, "")])

    def test_foreign(self):
        self.assertTrue(parse_details("COMPUTER - 1 NOS @ Rs 1,800 (PRICE IN USD)")[0]["foreign"])

    def test_match_needs_every_size_and_prefers_closest(self):
        m = Matcher({"A": "CONTACT BAND 12 X 2 X 840 MM", "B": "CONTACT BAND 12 X 2 X 945 MM", "C": "CEMENT", "D": "CEMENT WHITE BAG"})
        self.assertEqual(m.find("CONTACT BAND SIZE 12X2X840MM"), ["A"])
        self.assertEqual(m.find("CEMENT")[0], "C")
        self.assertEqual(m.find("CONTACT BAND 12X2X999MM"), [])

    def test_stock_months(self):
        s = stock_months({"A": 10}, [("A", "2026-04", 5, 3), ("A", "2026-06", 0, 4)], {"A": 9}, ["2026-04", "2026-05", "2026-06"])
        self.assertEqual([s["A", m][2] for m in ("2026-04", "2026-05", "2026-06")], [12, 12, 9])


if __name__ == "__main__":
    unittest.main()
