from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from agent_bench.core import distribution, summarize
from agent_bench.video import from_comparison


ROOT = Path(__file__).resolve().parents[1]


def demo():
    return json.loads((ROOT / "examples/demo.json").read_text(encoding="utf-8"))


def video_row():
    return {
        "id": "vid-01", "category": "animation", "query": "example prompt",
        "image": "asset-path", "our_status": "verified", "our_video": "our.mp4", "gpt_video": "other.mp4",
        "gpt_rubric": [{"check": "motion", "passed": 1}],
        "ours": {"rubric": [{"check": "motion", "passed": None, "evidence": "not decided"}]},
        "our_timing": {"wall_seconds": 5}, "gpt_timing": {"stage_sum_seconds": 7},
        "gsb": None,
    }


class SummaryTests(unittest.TestCase):
    def test_coverage_safety_and_gsb_use_separate_denominators(self):
        overall = summarize(demo())["all"]
        candidate = overall["systems"]["candidate"]
        self.assertEqual(candidate["output_success_rate"], 3 / 4)
        self.assertEqual(candidate["acceptance"], {"passed": 2, "failed": 1, "undetermined": 1})
        self.assertEqual(candidate["accepted_rate_all_expected"], 2 / 4)
        self.assertEqual(candidate["criteria_on_successful_outputs"]["passed"], 5)
        self.assertEqual(candidate["policy"]["violations"], 1)
        baseline = overall["systems"]["baseline"]
        self.assertEqual(baseline["failure_stages"], {"render": 1})
        self.assertEqual(baseline["statuses"]["pending"], 1)
        self.assertEqual(overall["gsb"]["comparable_pairs"], 2)
        self.assertEqual(overall["gsb"]["judged_pairs"], 1)
        self.assertEqual(overall["gsb"]["coverage"], 1 / 4)
        self.assertEqual(overall["gsb"]["counts"], {"G": 1, "S": 0, "B": 0})
        self.assertEqual(overall["gsb"]["rates"]["G"], 1)
        self.assertEqual(overall["paired_latency"]["by_basis"]["start_to_artifact"]["candidate"]["p50"], 3.1)

    def test_repeatability_only_uses_fully_decided_cases(self):
        systems = summarize(demo())["all"]["systems"]
        self.assertEqual(systems["candidate"]["repeatability"]["fully_decided_cases"], 1)
        self.assertEqual(systems["candidate"]["repeatability"]["every_time"], 1)
        self.assertEqual(systems["baseline"]["repeatability"]["every_time"], 0)

    def test_missing_policy_review_can_block_acceptance(self):
        data = demo()
        del data["runs"][0]["policy"]
        result = summarize(data)["all"]["systems"]["candidate"]
        self.assertEqual(result["acceptance"], {"passed": 1, "failed": 1, "undetermined": 2})
        self.assertEqual(result["repeatability"]["fully_decided_cases"], 0)

    def test_rejects_verdict_for_failed_output(self):
        data = demo()
        data["reviews"].append({"case_id": "task-01", "repeat": 2, "verdict": "G"})
        with self.assertRaisesRegex(ValueError, "two successful"):
            summarize(data)

    def test_rejects_duplicate_runs_and_unknown_checks(self):
        data = demo()
        data["runs"].append(deepcopy(data["runs"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate run"):
            summarize(data)
        data["runs"].pop()
        data["runs"][0]["checks"]["not-in-rubric"] = False
        with self.assertRaisesRegex(ValueError, "undeclared"):
            summarize(data)

    def test_percentiles_and_empty_values(self):
        self.assertEqual(distribution([7, 3, 5, 1]), {"n": 4, "p50": 4, "p95": 7})
        self.assertIsNone(distribution([])["p95"])
        data = demo()
        data["reviews"] = []
        self.assertIsNone(summarize(data)["all"]["gsb"]["rates"]["G"])


class VideoTests(unittest.TestCase):
    def test_different_timing_bases_are_not_directly_compared(self):
        normalized = from_comparison([video_row()])
        self.assertNotIn("query", json.dumps(normalized))
        self.assertNotIn("asset-path", json.dumps(normalized))
        overall = summarize(normalized)["all"]
        self.assertEqual(overall["paired_latency"], {"different_basis_pairs": 1, "by_basis": {}})
        self.assertEqual(overall["systems"]["candidate"]["acceptance"]["undetermined"], 1)
        self.assertEqual(overall["gsb"]["judged_pairs"], 0)

    def test_visible_previous_artifact_is_not_credited(self):
        row = video_row()
        row.update(our_status="previous", rerun_status="failed", fallback_revision="old",
                   rerun_failure_stage="render")
        overall = summarize(from_comparison([row]))["all"]
        self.assertEqual(overall["systems"]["candidate"]["statuses"]["failed"], 1)
        self.assertEqual(overall["systems"]["candidate"]["successful_latency_by_basis"], {})
        self.assertEqual(overall["gsb"]["comparable_pairs"], 0)

    def test_rejects_mixed_video_revisions(self):
        first, second = video_row(), video_row()
        first["our_revision"] = "old"
        second.update(id="vid-02", our_revision="new")
        with self.assertRaisesRegex(ValueError, "mixes candidate revisions"):
            from_comparison([first, second])


class CliTests(unittest.TestCase):
    def test_cli_evaluates_fixture_without_overwriting_output(self):
        with TemporaryDirectory() as temp:
            out = Path(temp) / "summary.json"
            args = [sys.executable, "-m", "agent_bench", "summarize", "examples/demo.json", "-o", str(out)]
            subprocess.run(args, cwd=ROOT, check=True)
            first = out.read_text(encoding="utf-8")
            self.assertEqual(json.loads(first)["all"]["cases"], 2)
            collision = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(collision.returncode, 2)
            self.assertEqual(out.read_text(encoding="utf-8"), first)


if __name__ == "__main__":
    unittest.main()
