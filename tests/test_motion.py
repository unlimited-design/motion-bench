import json
import subprocess
import sys
import unittest

from agent_bench.motion import motion_summary, rubric_template
from agent_bench.video import from_comparison

from test_bench import ROOT, video_row


def fixture(name):
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.bundle = fixture("motion-demo.json")
        self.rubric = fixture("motion-rubric.json")

    def test_motion_dimensions_use_matched_checks_and_do_not_impute_missing(self):
        report = motion_summary(self.bundle, rubric=self.rubric)
        motion = report["motion"]
        self.assertEqual(motion["criteria"], 5)
        self.assertEqual(motion["untagged_criteria"], 0)
        self.assertEqual(report["all"]["gsb"]["counts"], {"G": 1, "S": 0, "B": 0})
        dims = motion["dimensions"]
        self.assertEqual(dims["timing"]["paired_checks"]["candidate_only_pass"], 1)
        self.assertEqual(dims["contact_physics"]["paired_checks"]["candidate_minus_baseline_pass_rate"], 1)
        self.assertEqual(dims["camera"]["systems"]["candidate"]["undetermined"], 1)
        self.assertEqual(dims["camera"]["paired_checks"]["judged"], 0)
        self.assertIsNone(dims["camera"]["paired_checks"]["candidate_minus_baseline_pass_rate"])
        self.assertEqual(dims["trajectory"]["systems"]["candidate"]["no_verified_video"], 1)
        self.assertEqual(dims["trajectory"]["systems"]["candidate"]["failed"], 0)
        self.assertIsNone(dims["state_transition"]["systems"]["baseline"]["judged_coverage"])

    def test_track_filter_also_slices_gsb_and_denominators(self):
        report = motion_summary(self.bundle, rubric=self.rubric, tracks=["animal_motion", "human_motion"])
        self.assertEqual(report["all"]["cases"], 2)
        self.assertEqual(report["all"]["gsb"]["judged_pairs"], 0)
        self.assertEqual(report["facets"]["input_type"]["image_query"]["cases"], 2)
        self.assertEqual(set(report["facets"]["difficulty"]), {"easy", "hard"})
        self.assertEqual(report["motion"]["criteria"], 3)
        with self.assertRaisesRegex(ValueError, "requested track"):
            motion_summary(self.bundle, tracks=["not-a-track"])

    def test_round_trip_template_never_guesses_labels(self):
        report = motion_summary(self.bundle, rubric=rubric_template(self.bundle))
        self.assertEqual(report["motion"]["untagged_criteria"], 5)
        self.assertEqual(report["motion"]["dimensions"]["camera"]["criteria"], 0)

    def test_pairing_never_crosses_repetitions(self):
        self.bundle["repetitions"] = 2
        self.bundle["runs"][1]["repeat"] = 2  # Move the human baseline result to the other slot.
        metric = motion_summary(self.bundle, rubric=self.rubric)["motion"]["dimensions"]["articulation"]
        self.assertEqual(metric["expected_checks_per_system"], 2)
        self.assertEqual(metric["systems"]["candidate"]["judged_coverage"], 0.5)
        self.assertEqual(metric["systems"]["baseline"]["judged_coverage"], 0.5)
        self.assertEqual(metric["paired_checks"]["judged"], 0)

    def test_rejects_stale_or_invalid_tags(self):
        case = self.rubric["cases"]["demo-human"]
        case["old wording"] = ["timing"]
        with self.assertRaisesRegex(ValueError, "differs from frozen input"):
            motion_summary(self.bundle, rubric=self.rubric)
        del case["old wording"]
        case["The camera keeps both feet in frame"] = ["camera", "camera"]
        with self.assertRaisesRegex(ValueError, "unique"):
            motion_summary(self.bundle, rubric=self.rubric)
        case["The camera keeps both feet in frame"] = ["not-a-dimension"]
        with self.assertRaisesRegex(ValueError, "unknown motion dimension"):
            motion_summary(self.bundle, rubric=self.rubric)

    def test_blind_comparison_uses_matching_blind_rubrics_and_verdict(self):
        row = video_row()
        row.update(id="HUM-01", difficulty="easy", input_type="image_query", gsb="S",
                   blind_reference={"rubric": [{"check": "motion", "passed": 0}]}, blind_gsb="G")
        row["ours"]["rubric"][0]["passed"] = 1
        blind = from_comparison([row], review_mode="blind")
        fixed = from_comparison([row])
        self.assertEqual(blind["runs"][1]["checks"], {"motion": False})
        self.assertEqual(fixed["runs"][1]["checks"], {"motion": True})
        self.assertEqual(blind["reviews"][0]["verdict"], "G")
        self.assertEqual(fixed["reviews"][0]["verdict"], "S")
        self.assertEqual(blind["cases"][0]["track"], "human_motion")
        self.assertEqual(blind["cases"][0]["input_type"], "image_query")
        row["blind_reference"]["rubric"][0]["check"] = "other"
        with self.assertRaisesRegex(ValueError, "blind rubric differs"):
            from_comparison([row], review_mode="blind")

    def test_missing_blind_review_never_falls_back_to_historical_verdict(self):
        row = video_row()
        row["gsb"] = "B"
        blind = from_comparison([row], review_mode="blind")
        self.assertTrue(all("checks" not in r for r in blind["runs"]))
        overall = motion_summary(blind)["all"]
        self.assertEqual(overall["gsb"]["comparable_pairs"], 1)
        self.assertEqual(overall["gsb"]["judged_pairs"], 0)
        row["blind_gsb"] = "G"
        with self.assertRaisesRegex(ValueError, "blind verdict has no paired blind rubric"):
            from_comparison([row], review_mode="blind")

    def test_cli_motion_report_and_template(self):
        cmd = [sys.executable, "-B", "-m", "agent_bench"]
        report = subprocess.check_output(cmd + ["motion-report", "examples/motion-demo.json",
                                     "--rubric", "examples/motion-rubric.json", "--track", "object_motion"], cwd=ROOT)
        self.assertEqual(json.loads(report)["motion"]["criteria"], 2)
        template = subprocess.check_output(cmd + ["motion-template", "examples/motion-demo.json"], cwd=ROOT)
        self.assertEqual(json.loads(template), rubric_template(self.bundle))
