import unittest

from scripts.ci.benchmark_dispersion import parse_samples, summarize


class BenchmarkDispersionTests(unittest.TestCase):
    def test_summary_retains_samples_and_reports_dispersion(self):
        header = "backend,kernel,batch,actions,combos,ns_per_element\n"
        runs = [parse_samples(header + f"cpu_ref,strategy,100,2,0,{value}\n")
                for value in (1, 2, 3)]
        case = summarize(runs)[0]
        self.assertEqual(case["ns_per_element"], [1, 2, 3])
        self.assertEqual(case["median"], 2)
        self.assertEqual(case["mad"], 1)
        self.assertEqual(case["cv"], 0.5)

    def test_invalid_or_inconsistent_samples_are_rejected(self):
        header = "backend,kernel,batch,actions,combos,ns_per_element\n"
        for value in ("nan", "inf", "0", "-1"):
            with self.assertRaises(ValueError):
                parse_samples(header + f"cpu_ref,strategy,100,2,0,{value}\n")
        row = "cpu_ref,strategy,100,2,0,1\n"
        with self.assertRaises(ValueError):
            parse_samples(header + row + row)
        with self.assertRaises(ValueError):
            summarize([{"a": 1}, {"b": 1}])


if __name__ == "__main__":
    unittest.main()
