"""Unit tests for the dye reference rack ledger, mixer planner and repeat check."""

import unittest
from fractions import Fraction

import numpy as np

from capillarybench.dye_demo import dye_frames, example_geometry
from capillarybench.dyerack import (
    dye_mix_plan,
    dye_rack_ledger,
    dye_rack_repeat,
    plan_mixes,
)
from capillarybench.frame import Frame
from capillarybench.values import InputError
from capillarybench.dye_demo import CENTRES, FILL_ROW, _encode


class DyeRackLedgerTest(unittest.TestCase):
    def setUp(self):
        self.frame, self.repeat = dye_frames()
        self.tubes, self.calibration = example_geometry()
        self.params = {"tubes": self.tubes, "calibration": self.calibration}

    def test_ledger_marks_short_tube_and_keeps_sealed_samples(self):
        report, _ = dye_rack_ledger(self.frame, self.params)
        by_label = {row["tube"]: row for row in report["tubes"]}
        # D3 is intentionally short of the volumetric line and stays in place.
        self.assertFalse(by_label["D3"]["mixer_eligible"])
        self.assertIn("off_volumetric_line", by_label["D3"]["evidence_issues"])
        self.assertEqual(by_label["D3"]["meniscus"]["lower_row"], 184)
        # Meniscus reports the lower of the adjacent original rows.
        for row in report["tubes"]:
            if row.get("meniscus"):
                self.assertEqual(row["meniscus"]["lower_row"], row["meniscus"]["upper_row"] + 1)
        # The two sealed samples are readable and mixer eligible but flagged sealed.
        for label in ("D7", "D8"):
            self.assertTrue(by_label[label]["sealed_sample"])
            self.assertTrue(by_label[label]["mixer_eligible"])
        self.assertEqual(report["statistics"]["retake_requested_tubes"], 1)

    def test_concentrations_read_as_exact_fractions(self):
        report, _ = dye_rack_ledger(self.frame, self.params)
        measured = {row["tube"]: row["concentration_fraction"]
                    for row in report["tubes"] if row.get("concentration_fraction")}
        self.assertEqual(measured["D1"], "0")
        self.assertEqual(measured["D2"], "1/4")
        self.assertEqual(measured["D4"], "1/2")
        self.assertEqual(measured["D6"], "1")
        self.assertEqual(measured["D7"], "1/8")
        self.assertEqual(measured["D8"], "5/8")

    def test_missing_read_point_requests_retake(self):
        broken = [dict(row) for row in self.tubes]
        del broken[0]["colour_point"]
        report, _ = dye_rack_ledger(self.frame, {"tubes": broken, "calibration": self.calibration})
        self.assertEqual(report["missing_read_points"], [{"tube": "D1", "missing": "colour_point"}])
        self.assertTrue(report["tubes"][0]["needs_retake"])
        self.assertFalse(report["tubes"][0]["mixer_eligible"])


class MixPlannerTest(unittest.TestCase):
    def setUp(self):
        frame, _ = dye_frames()
        tubes, calibration = example_geometry()
        self.ledger, _ = dye_rack_ledger(frame, {"tubes": tubes, "calibration": calibration})
        self.frame = frame

    def test_plan_preserves_sealed_samples_when_possible(self):
        params = {"rack_ledger": self.ledger, "max_mixes": 4,
                  "targets": [{"tube": "D1", "concentration": "1/8"}, {"tube": "D2", "concentration": "1/8"},
                              {"tube": "D5", "concentration": "7/8"}, {"tube": "D6", "concentration": "7/8"}]}
        path, opened, _, _ = plan_mixes(params)
        self.assertEqual(opened, 0)
        self.assertEqual(len(path), 2)
        report, _ = dye_mix_plan(self.frame, params)
        self.assertTrue(report["decision"]["feasible"])
        self.assertEqual(report["retained_sealed_samples"], ["D7", "D8"])
        self.assertEqual(report["opened_sealed_samples"], [])

    def test_equal_volume_average_and_no_external_liquid(self):
        params = {"rack_ledger": self.ledger, "max_mixes": 2,
                  "targets": [{"tube": "D1", "concentration": "1/8"}, {"tube": "D2", "concentration": "1/8"}]}
        report, _ = dye_mix_plan(self.frame, params)
        self.assertTrue(report["decision"]["feasible"])
        step = report["work_order"][0]
        self.assertEqual(step["blended_concentration"], "1/8")
        # Total dye amount is conserved by pairwise averaging.
        before = sum(Fraction(row["concentration"]) for row in report["starting_concentrations"])
        after = sum(Fraction(row["concentration"]) for row in report["final_concentrations"])
        self.assertEqual(before, after)

    def test_opening_a_sealed_sample_is_reported(self):
        params = {"rack_ledger": self.ledger, "max_mixes": 2,
                  "targets": [{"tube": "D1", "concentration": "1/16"}, {"tube": "D7", "concentration": "1/16"}]}
        report, _ = dye_mix_plan(self.frame, params)
        self.assertTrue(report["decision"]["feasible"])
        self.assertEqual(report["opened_sealed_samples"], ["D7"])
        self.assertEqual(report["retained_sealed_samples"], ["D8"])

    def test_infeasible_target_issues_no_work_order(self):
        params = {"rack_ledger": self.ledger, "max_mixes": 4,
                  "targets": [{"tube": "D1", "concentration": "1/3"}]}
        path, _, _, _ = plan_mixes(params)
        self.assertIsNone(path)
        report, _ = dye_mix_plan(self.frame, params)
        self.assertFalse(report["decision"]["feasible"])
        self.assertNotIn("work_order", report)

    def test_mixer_budget_is_respected(self):
        # D5 (3/4) and D6 (1) reach 7/8 in one operation; zero allowed mixes must fail.
        params = {"rack_ledger": self.ledger, "max_mixes": 1,
                  "targets": [{"tube": "D1", "concentration": "7/8"}]}
        report, _ = dye_mix_plan(self.frame, params)
        self.assertFalse(report["decision"]["feasible"])


class RepeatCheckTest(unittest.TestCase):
    def setUp(self):
        self.frame, self.repeat = dye_frames()
        tubes, calibration = example_geometry()
        self.ledger, _ = dye_rack_ledger(self.frame, {"tubes": tubes, "calibration": calibration})
        self.plan, _ = dye_mix_plan(self.frame, {
            "rack_ledger": self.ledger, "max_mixes": 2,
            "targets": [{"tube": "D1", "concentration": "1/8"}, {"tube": "D2", "concentration": "1/8"}]})
        self.params = {"ledger_finding": self.ledger, "plan_finding": self.plan}

    def test_retained_samples_keep_own_level_and_concentration(self):
        report, _ = dye_rack_repeat(self.repeat, self.params)
        statuses = {row["tube"]: row for row in report["retained_sample_checks"]}
        for label in ("D7", "D8"):
            self.assertEqual(statuses[label]["status"], "pass")
            self.assertTrue(statuses[label]["liquid_level_unchanged"])
            self.assertTrue(statuses[label]["concentration_unchanged"])

    def test_pre_mix_products_are_reported_as_errors_separately_from_missing_points(self):
        report, _ = dye_rack_repeat(self.repeat, self.params)
        self.assertEqual(report["missing_read_points"], [])
        labels = {error["tube"]: error["errors"] for error in report["observed_errors"]}
        self.assertIn("target_concentration_missed", labels["D1"])
        self.assertIn("target_concentration_missed", labels["D2"])

    def test_post_mix_products_pass(self):
        y, x = np.indices(self.repeat.shape)
        rgb = self.repeat.rgb.copy()
        shade = _encode(0.82 - 0.66 * 0.125)
        for centre in (CENTRES[0], CENTRES[1]):
            inner = (np.abs(x - centre) <= 17) & (y >= FILL_ROW)
            rgb[inner] = shade
        post = Frame(rgb, self.repeat.valid, self.repeat.metadata)
        report, _ = dye_rack_repeat(post, self.params)
        self.assertEqual(report["statistics"]["products_passing"], 2)
        self.assertEqual(report["statistics"]["observed_errors"], 0)

    def test_meniscus_segments_are_revalidated(self):
        report, _ = dye_rack_repeat(self.repeat, self.params)
        d3 = next(row for row in report["meniscus_revalidation"] if row["tube"] == "D3")
        self.assertFalse(d3["at_volumetric_line"])
        self.assertTrue(d3["needs_retake"])
        d1 = next(row for row in report["meniscus_revalidation"] if row["tube"] == "D1")
        self.assertEqual(d1["repeat_lower_row"], d1["saved_lower_row"])

    def test_different_grid_is_rejected(self):
        mismatched = Frame(np.zeros((10, 10, 3), dtype=np.uint8),
                           np.ones((10, 10), dtype=bool), self.repeat.metadata)
        with self.assertRaises(InputError):
            dye_rack_repeat(mismatched, self.params)


if __name__ == "__main__":
    unittest.main()
