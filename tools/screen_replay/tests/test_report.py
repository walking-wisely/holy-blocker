import unittest

from tools.screen_replay import report


def scan(passes=1, reused=9, pending=0, action="allow", score=0.1, cpu=1000, wall=2000):
    return {
        "cpu_us": cpu,
        "wall_us": wall,
        "passes": passes,
        "reused": reused,
        "pending": pending,
        "unfinished": False,
        "failures": 0,
        "action": action,
        "score": score,
    }


class ParseTest(unittest.TestCase):
    def test_splits_scans_from_totals(self):
        run = report.parse(
            '{"cpu_us": 5, "passes": 1}\n{"total_cpu_us": 90, "read_cpu_us": 30}\n'
        )

        self.assertEqual(run.scans, [{"cpu_us": 5, "passes": 1}])
        self.assertEqual((run.total_cpu_us, run.read_cpu_us), (90, 30))

    def test_refuses_output_cut_short(self):
        with self.assertRaises(ValueError):
            report.parse('{"cpu_us": 5, "passes": 1}\n')


class SummaryTest(unittest.TestCase):
    def test_divides_cpu_by_scans_and_by_passes(self):
        run = report.Run(
            [scan(passes=3, cpu=6000, wall=9000), scan(passes=1, cpu=2000, wall=3000)],
            total_cpu_us=12000,
            read_cpu_us=2000,
        )

        summary = report.summarise(run, interval=0.5)

        self.assertEqual(summary["scans"], 2)
        self.assertEqual(summary["passes"], 4)
        self.assertEqual(summary["reused"], 18)
        self.assertEqual(summary["cpu ms/scan"], 5.0)
        self.assertEqual(summary["cpu ms/pass"], 2.5)
        self.assertEqual(summary["in-call cpu ms/scan"], 4.0)
        self.assertEqual(summary["wall ms/scan"], 6.0)

    def test_counts_scans_longer_than_the_interval(self):
        run = report.Run([scan(wall=600_000), scan(wall=400_000)], 0, 0)

        self.assertEqual(report.summarise(run, interval=0.5)["overruns"], 1)

    def test_has_no_cpu_per_pass_without_passes(self):
        run = report.Run([scan(passes=0)], 1000, 0)

        self.assertIsNone(report.summarise(run, interval=0.5)["cpu ms/pass"])

    def test_means_skip_missing_values(self):
        means = report.mean([{"a": 1.0, "b": None}, {"a": 3.0, "b": None}])

        self.assertEqual(means, {"a": 2.0, "b": None})


class WorkTest(unittest.TestCase):
    def test_the_same_work_has_no_differences(self):
        first = report.Run([scan(cpu=1, score=0.10)], 0, 0)
        second = report.Run([scan(cpu=2, score=0.12)], 0, 0)

        differing, score = report.compare(first, second)

        self.assertEqual(differing, 0)
        self.assertAlmostEqual(score, 0.02)

    def test_counts_scans_that_differ_in_work_or_verdict(self):
        first = report.Run([scan(), scan(), scan()], 0, 0)
        second = report.Run([scan(passes=2), scan(action="block"), scan()], 0, 0)

        self.assertEqual(report.compare(first, second)[0], 2)

    def test_counts_missing_scans(self):
        first = report.Run([scan(), scan()], 0, 0)
        second = report.Run([scan()], 0, 0)

        self.assertEqual(report.compare(first, second)[0], 1)

    def test_ignores_scores_one_side_lacks(self):
        first = report.Run([scan(score=None)], 0, 0)
        second = report.Run([scan(score=0.5)], 0, 0)

        self.assertEqual(report.compare(first, second), (1, 0.0))


class BuildSpecTest(unittest.TestCase):
    def test_a_checkout_alone_takes_the_default_model(self):
        self.assertEqual(report.build_spec("a/b", "m.mlpackage"), ("a/b", "m.mlpackage"))

    def test_a_checkout_can_name_its_model(self):
        self.assertEqual(report.build_spec("a/b=n.mlpackage", "m.mlpackage"), ("a/b", "n.mlpackage"))

    def test_refuses_a_checkout_without_a_model(self):
        for spec, default in (("a/b", None), ("a/b=", "m.mlpackage"), ("=n.mlpackage", None)):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                report.build_spec(spec, default)


class OrderTest(unittest.TestCase):
    def test_reverses_every_other_round(self):
        self.assertEqual(report.order(0, 3), [0, 1, 2])
        self.assertEqual(report.order(1, 3), [2, 1, 0])
        self.assertEqual(report.order(2, 3), [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
