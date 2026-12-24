import base64
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from agent_bench.__main__ import _check_identity
from agent_bench.motion import DIMENSIONS, motion_summary
from agent_bench.runner import _demo_frame, _judge, _report_error, _report_html, dataset
from agent_bench.sampling import MAX_FRAMES, sample_frames


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
MEDIA = shutil.which("ffmpeg") and shutil.which("ffprobe")


def setUpModule():
    REPORTS.mkdir(exist_ok=True)


def cli(*args, check=True, **env):
    # No inherited service credentials, endpoints or HTTP proxies.
    return subprocess.run([sys.executable, "-m", "agent_bench", *args], cwd=ROOT, timeout=60,
                          env={"PATH": os.environ["PATH"], "TMPDIR": str(REPORTS),
                               "no_proxy": "*", **env},
                          capture_output=True, text=True, check=check)


def verify_video(test, path):
    probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)])
    streams = json.loads(probe)["streams"]
    test.assertEqual([s["codec_type"] for s in streams], ["video"])
    test.assertEqual(streams[0]["codec_name"], "h264")
    test.assertAlmostEqual(float(streams[0]["duration"]), 6.0, places=1)
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                   check=True, timeout=20)


class RunnerTests(unittest.TestCase):
    def test_git_identity_validates_both_roles_without_echoing_values(self):
        def response(name, address):
            ident = f"{name} <{address}> 1234567890 +0000\n".encode()
            return subprocess.CompletedProcess([], 0, ident)

        domain = "users.noreply.github.com"
        valid = response("Public", f"123+example@{domain}")
        with patch("subprocess.run", side_effect=[valid, valid]):
            _check_identity("Public")
        for invalid in (response("Private", f"123+example@{domain}"),
                        response("Public", "private@example.invalid"),
                        response("Public", f"other@{domain}")):
            with patch("subprocess.run", side_effect=[valid, invalid]):
                with self.assertRaises(ValueError) as caught:
                    _check_identity("Public")
                self.assertNotIn("@", str(caught.exception))
                self.assertNotIn("Private", str(caught.exception))

    def test_report_errors_exclude_private_text(self):
        error = HTTPError("private-location", 503, "private-reason", {}, None)
        self.assertEqual(_report_error(error), "HTTP Error 503")
        for exc in (OSError("private-path"), ValueError("private-url"), RuntimeError("private-key")):
            self.assertNotIn("private", _report_error(exc))

    def test_scene_export_is_complete_and_offline(self):
        with TemporaryDirectory(dir=REPORTS) as folder:
            path = Path(folder) / "new" / "scenes.json"
            args = ("export-dataset", "--dataset", "motion-scenes40", "--out", path)
            cli(*args, PATH="")
            export = json.loads(path.read_text())
            self.assertEqual(cli(*args, check=False).returncode, 2)
            self.assertEqual(json.loads(path.read_text()), export)
        cases = export["cases"]
        self.assertEqual(cases, dataset("motion-scenes40"))
        self.assertEqual(export["duration_seconds"], 6)
        tracks = {"HUM": "human_motion", "ANI": "animal_motion", "OBJ": "object_motion",
                  "SCI": "science", "PIC": "picture_book"}
        self.assertEqual(Counter(c["track"] for c in cases), dict.fromkeys(tracks.values(), 8))
        self.assertEqual({c["track"] for c in cases[:5]}, set(tracks.values()))
        self.assertEqual({c["id"] for c in cases}, {f"{p}-{i:02d}" for p in tracks for i in range(1, 9)})
        self.assertEqual(len({c["prompt"] for c in cases}), 40)
        self.assertEqual(len({check for c in cases for check in c["checks"]}), 120)
        for case in cases:
            self.assertEqual(case["track"], tracks[case["id"][:3]])
            self.assertEqual(case["input_type"], "text")
            self.assertIn(case["difficulty"], ("easy", "medium", "hard"))
            self.assertEqual(len(case["checks"]), 3)
            self.assertEqual(list(case["check_tags"]), case["checks"])
            self.assertGreaterEqual(len(set().union(*case["check_tags"].values())), 2)
            for check, tags in case["check_tags"].items():
                self.assertIn(check, case["prompt"])
                self.assertTrue(tags and set(tags) <= set(DIMENSIONS))
        bundle = dict(export, systems=["a", "b"], repetitions=1, runs=[])
        stats = motion_summary(bundle)
        self.assertEqual(stats["motion"]["untagged_criteria"], 0)
        self.assertTrue(all(d["criteria"] for d in stats["motion"]["dimensions"].values()))
        override = motion_summary(bundle, rubric={"version": 1, "cases": {}})
        self.assertEqual(override["motion"]["untagged_criteria"], 120)

    def test_no_scene_demo_or_invalid_budgets(self):
        with TemporaryDirectory(dir=REPORTS) as folder:
            for mode in ("auto", "demo"):
                result = cli("run", "--dataset", "motion-scenes40", "--judge", mode,
                             "--out", folder, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn("motion-scenes40 has no demo", result.stderr)
            for option in [("--max-frames", "1"), ("--max-frames", str(MAX_FRAMES + 1)),
                           ("--sampling", "unknown")]:
                self.assertEqual(cli("run", *option, "--out", folder, check=False).returncode, 2)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_motion40_has_distinct_task_text_and_three_checks(self):
        cases = dataset()
        self.assertEqual(len(cases), 40)
        self.assertEqual(len({case["id"] for case in cases}), 40)
        self.assertEqual(len({case["prompt"] for case in cases}), 40)
        self.assertTrue(all(len(case["checks"]) == 3 and case["track"] and case["difficulty"] for case in cases))
        self.assertEqual(len({tuple(c["checks"]) for c in cases}), 40)
        for case in cases:
            self.assertEqual((case["track"], case["input_type"]), ("object_motion", "text"))
            self.assertIn(case["dimension"], DIMENSIONS)
            self.assertTrue(all(check in case["prompt"] for check in case["checks"]))
            for frame in (0, 15, 30, 45, 59):
                self.assertEqual(len(_demo_frame(case, "candidate", frame)), 400 * 300 * 3)

    def test_demo_keyframes_match_prompts(self):
        for side in ("candidate", "baseline"):
            def visible(case, frame, x, y):
                pixels = _demo_frame(dataset()[case - 1], side, frame)
                return pixels[3 * (400 * y + x)] < 100

            for frame, x in [(0, 50), (20, 200), (35, 200), (59, 50)]:
                self.assertTrue(visible(1, frame, x, 150))
            for frame, y in [(0, 250), (20, 50), (35, 50), (59, 250)]:
                self.assertTrue(visible(2, frame, 200, y))
            for frame, x, y in [(0, 50, 50), (30, 200, 150), (59, 350, 250)]:
                self.assertTrue(visible(3, frame, x + 17, y + 17))  # square corner
            self.assertTrue(visible(4, 0, 200, 110))
            self.assertTrue(visible(4, 15, 240, 150))
            self.assertTrue(visible(5, 59, 170, 150))
            self.assertFalse(visible(5, 59, 200, 150))
            self.assertTrue(visible(5, 59, 230, 150))
            self.assertFalse(visible(10, 30, 200, 150))

    def test_judge_uses_fake_openai_compatible_http_and_validates_schema(self):
        case = dataset()[0]
        response_data = {"choices":[{"message":{"content":json.dumps({
            "A":{"checks":{c:1 for c in case["checks"]},"evidence":{c:"visible" for c in case["checks"]}},
            "B":{"checks":{c:None for c in case["checks"]},"evidence":{c:"uncertain" for c in case["checks"]}},
        })}}]}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(response_data).encode()
        args=type("Args",(),{"api_key_env":"MOTION_TEST_KEY","judge_model":"fake","judge_url":"http://fake/v1","timeout":2})()
        with patch.dict(os.environ,{"MOTION_TEST_KEY":"not-a-real-secret"}), patch("agent_bench.runner.urllib.request.urlopen",return_value=Response()) as call:
            result,_=_judge(case,[(0.0, b"frame")],[(0.0, b"frame")],args)
        self.assertEqual(result[0][case["checks"][0]],1)
        request=call.call_args.args[0]
        self.assertEqual(request.full_url,"http://fake/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"),"Bearer not-a-real-secret")

    def test_html_escapes_user_text(self):
        with TemporaryDirectory(dir=REPORTS) as folder:
            path=Path(folder)/"r.html"
            data={"mode":"<script>bad</script>","cases":[{"id":"<x>","prompt":"<img src=x onerror=bad>","checks":["criterion"]}],"systems":["A","B"],"runs":[],"reviews":[],"version":1,"repetitions":1,"comparison":["A","B"]}
            _report_html(data,path)
            content=path.read_text()
            self.assertNotIn("<script>bad</script>",content)
            self.assertNotIn("<img src=x",content)

    @unittest.skipUnless(MEDIA, "ffmpeg and ffprobe required")
    def test_offline_demo_generates_playable_pair_and_json(self):
        with TemporaryDirectory(dir=REPORTS) as folder:
            out=Path(folder)/"out"
            cli("run", "--limit", "1", "--judge", "demo", "--out", out,
                MOTION_BENCH_GENERATOR_URL="http://127.0.0.1:1", MOTION_BENCH_JUDGE_URL="http://127.0.0.1:1")
            data=json.loads((out/"results.json").read_text())
            self.assertIn("NOT A REAL EVALUATION",data["mode"])
            self.assertEqual(len(data["runs"]),2)
            for run in data["runs"]:
                verify_video(self, out / run["video"])
            self.assertEqual(data["failed_checks_by_task_dimension"]["baseline"], {"timing": 1})
            self.assertIn(data["mode"], (out/"report.html").read_text())
            self.assertEqual(cli("run", "--judge", "demo", "--out", out, check=False).returncode, 2)

    def test_explicit_real_mode_does_not_fall_back_to_demo(self):
        with TemporaryDirectory(dir=REPORTS) as folder:
            result = cli("run", "--judge", "openai-compatible", "--out", folder, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(list(Path(folder).iterdir()))


def silent_clip(path, source, filters="null"):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-f", "lavfi", "-i", source,
                    "-vf", filters, "-vsync", "0", "-an", "-c:v", "libx264", "-threads", "2",
                    "-pix_fmt", "yuv420p", str(path)], check=True, timeout=20)
    return path


def pixel(jpeg):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", "pipe:0", "-vf", "scale=1:1",
                                    "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "-"],
                                   input=jpeg, timeout=10)


@unittest.skipUnless(MEDIA, "ffmpeg and ffprobe required")
class SamplingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=REPORTS)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_late_burst_and_real_last_frame(self):
        # Six frames of a moving white block followed much later by one red frame.
        burst = ",".join(f"drawbox=x={20*i}:y=20:w=40:h=60:c=white:t=fill:enable='eq(n,{151+i})'"
                         for i in range(6))
        clip = silent_clip(self.root / "late ; $ (event).mp4", "color=black:s=160x100:r=20:d=10",
                           burst + ",drawbox=c=red:t=fill:enable='eq(n,199)'")
        hits = {}
        for mode in ("adaptive", "uniform"):
            frames = sample_frames(clip, self.root, sampling=mode)
            times = [t for t, _ in frames]
            self.assertEqual(times, sorted(set(times)))
            self.assertEqual((times[0], times[-1]), (0, 9.95))
            self.assertLessEqual(len(times), 12)
            self.assertLess(max(b - a for a, b in zip(times, times[1:])), 2.1)
            self.assertLess(max(pixel(frames[0][1])), 10)
            self.assertGreater(pixel(frames[-1][1])[0], 240)
            hits[mode] = sum(7.55 <= t <= 7.80 for t in times)
            for t, jpeg in frames:
                if 7.55 <= t <= 7.80:
                    self.assertGreater(min(pixel(jpeg)), 20)
        self.assertGreater(hits["adaptive"], hits["uniform"])
        self.assertGreaterEqual(hits["adaptive"], 2)
        self.assertEqual([t for t, _ in sample_frames(clip, self.root, 2)], [0, 9.95])

    def test_static_short_and_sparse_vfr(self):
        for duration, expected in (("0.05", [0]), ("0.15", [0, 0.05, 0.1])):
            clip = silent_clip(self.root / f"{duration}.mp4", f"color=red:s=100x80:r=20:d={duration}")
            self.assertEqual([t for t, _ in sample_frames(clip, self.root)], expected)
        low = silent_clip(self.root / "slow.mp4", "color=blue:s=100x80:r=1/3:d=120")
        self.assertEqual(len(sample_frames(low, self.root)), 6)
        self.assertEqual(len(sample_frames(low, self.root, MAX_FRAMES, "uniform")), MAX_FRAMES)
        self.assertEqual([t for t, _ in sample_frames(low, self.root, 3)], [0, 57, 117])
        vfr = silent_clip(self.root / "vfr.mp4", "color=red:s=100x80:r=10:d=10",
                          "select='eq(n,0)+eq(n,1)+eq(n,2)+eq(n,49)+eq(n,99)'")
        for mode in ("uniform", "adaptive"):
            self.assertEqual([t for t, _ in sample_frames(vfr, self.root, 3, mode)], [0, 4.9, 9.9])
        self.assertFalse(list(self.root.glob("frames-*")))

    def test_decode_limit_rejects_instead_of_truncating(self):
        clip = silent_clip(self.root / "many.mp4", "color=blue:s=100x80:r=10:d=1")
        with patch("agent_bench.sampling.MAX_DECODED", 5):
            with self.assertRaisesRegex(ValueError, "exceeds 5"):
                sample_frames(clip, self.root)
        self.assertFalse(list(self.root.glob("frames-*")))


@unittest.skipUnless(MEDIA, "ffmpeg and ffprobe required")
class HttpRunnerTests(unittest.TestCase):
    def serve(self, respond):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                status, mime, body = respond(self.path, self.headers["Authorization"], payload)
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        tmp = TemporaryDirectory(dir=REPORTS)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clips = {}
        for model, color in (("fake/red", "red"), ("fake/blue", "blue")):
            path = self.root / f"{color}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            f"color={color}:s=400x300:r=10:d=6", "-an", "-c:v", "libx264",
                            "-threads", "2", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=20)
            self.clips[model] = path.read_bytes()
        self.generations, self.judgments = [], []
        self.generator = self.serve(self.generate) + "/generate"
        self.judge = self.serve(self.review) + "/v1"
        self.out = self.root / "result"

    def generate(self, path, auth, payload):
        self.generations.append((path, auth, payload))
        clip = self.clips[payload["model"]]
        if clip is None:
            return 503, "text/plain", b"unavailable"
        if payload["model"] == "fake/red":
            return 200, "video/mp4", clip
        return 200, "application/json", json.dumps({"video_base64": base64.b64encode(clip).decode()}).encode()

    def review(self, path, auth, payload):
        self.judgments.append((path, auth, payload))
        content = payload["messages"][1]["content"]
        checks = json.loads(content[0]["text"].split("\nCriteria: ")[1])
        result = {}
        for label in "AB":
            # A wins by default. Identify the actual media independently of the label.
            first = next(i for i, item in enumerate(content) if item.get("text", "").startswith(label + " frame"))
            jpeg = base64.b64decode(content[first + 1]["image_url"]["url"].split(",")[1], validate=True)
            rgb = pixel(jpeg)
            color = "red" if rgb[0] > rgb[2] else "blue"
            result[label] = {"checks": dict.fromkeys(checks, int(label == "A")),
                             "evidence": dict.fromkeys(checks, f"0s: {color}")}
        if len(self.judgments) == 3:
            result["A"]["checks"][checks[0]] = None
        elif len(self.judgments) == 4:
            del result["B"]["checks"][checks[1]]
        elif len(self.judgments) == 5:
            result["B"]["checks"] = result["A"]["checks"]
        response = {"choices": [{"message": {"content": json.dumps(result)}}]}
        return 200, "application/json", json.dumps(response).encode()

    def invoke(self, limit, *source, dataset_name="motion40"):
        return cli("run", "--dataset", dataset_name, "--limit", str(limit),
                   "--model", "fake/red", "--baseline", "fake/blue", *source,
                   "--judge", "openai-compatible", "--judge-url", self.judge,
                   "--judge-model", "fake-vision", "--api-key-env", "TEST_JUDGE",
                   "--generator-key-env", "TEST_GEN", "--report", "html", "--out", self.out,
                   TEST_JUDGE="dummy-judge", TEST_GEN="dummy-generator")

    def test_redacted_reports_keep_scores_without_identifiers(self):
        self.invoke(1, "--generator-url", self.generator, "--redact-report")
        raw = (self.out / "results.json").read_text()
        page = (self.out / "report.html").read_text()
        data = json.loads(raw)
        self.assertEqual(data["systems"], ["candidate", "baseline"])
        self.assertEqual(len(data["reviews"]), 1)
        self.assertIn("Decoded videos</th><td>1</td><td>1</td>", page)
        for run in data["runs"]:
            self.assertNotIn("video", run)
            self.assertNotIn("evidence", run)
        for marker in ("fake/red", "fake/blue", ".mp4", "0s: red", "0s: blue", "<video"):
            self.assertNotIn(marker, raw + page)

    def test_scenes_blind_times_tags_and_coverage(self):
        cases = dataset("motion-scenes40")[:5]
        dirs = [self.root / "private-first", self.root / "private-second"]
        late = silent_clip(self.root / "long.mp4", "color=red:s=160x100:r=10:d=9",
                           "drawbox=c=white:t=fill:enable='between(n,72,74)'").read_bytes()
        for folder, clip in zip(dirs, (late, self.clips["fake/blue"])):
            folder.mkdir()
            for case in cases:
                (folder / (case["id"] + ".mp4")).write_bytes(clip)
        self.invoke(5, "--candidate-dir", dirs[0], "--baseline-dir", dirs[1],
                    "--max-frames", "8", dataset_name="motion-scenes40")
        self.assertFalse(self.generations)
        self.assertEqual(len(self.judgments), 5)
        bundle = self.out / "results.json"
        data = json.loads(bundle.read_text())
        page = (self.out / "report.html").read_text()
        self.assertEqual(data["cases"], cases)
        self.assertEqual((data["sampling"], data["max_frames"]), ("adaptive", 8))
        for case, (_, _, payload) in zip(cases, self.judgments):
            self.assertIn(case["track"], page)
            for tags in case["check_tags"].values():
                self.assertIn(", ".join(tags), page)
            content = payload["messages"][1]["content"]
            self.assertIn(case["prompt"], content[0]["text"])
            for private in [*self.clips, case["id"], "private-first", "private-second", "dummy-"]:
                self.assertNotIn(private, json.dumps(payload))
            self.assertLessEqual(len(content), 1 + 2 * 2 * 8)
            for run in (r for r in data["runs"] if r["case_id"] == case["id"]):
                label = run["judge_label"]
                times = run["frame_timestamps"]
                self.assertEqual(times[-1], 8.9 if run["system"] == "fake/red" else 5.9)
                self.assertIn("Sampled frames (s): " + ", ".join(map(str, times)), page)
                self.assertEqual([c["text"] for c in content[1::2] if c["text"].startswith(label)],
                                 [f"{label} frame at {t} seconds" for t in times])
                self.assertLessEqual(len(times), 8)
            self.assertTrue(all(c["type"] == "image_url" for c in content[2::2]))
        stats = json.loads(cli("motion-report", bundle).stdout)
        self.assertEqual(stats["motion"]["untagged_criteria"], 0)
        self.assertEqual(set(stats["facets"]["track"]), {c["track"] for c in cases})
        self.assertEqual(stats["all"]["gsb"]["judged_pairs"], 3)
        self.assertEqual(stats["all"]["gsb"]["counts"]["S"], 1)
        self.assertEqual(page.count("GSB: unjudged"), 2)
        subset = json.loads(cli("motion-report", bundle, "--track", "picture_book").stdout)
        self.assertEqual(subset["motion"]["criteria"], 3)
        self.assertEqual(subset["motion"]["dimensions"]["state_transition"]["paired_checks"]["judged"], 1)

    def test_http_generation_blind_judge_and_legacy_cli(self):
        result = self.invoke(2, "--generator-url", self.generator)
        report = self.out / "report.html"
        bundle = self.out / "results.json"
        self.assertIn(f"Report: {report}", result.stdout)
        self.assertIn(f"JSON: {bundle}", result.stdout)
        page = report.read_text()
        data = json.loads(bundle.read_text())
        self.assertNotIn("dummy-", page + bundle.read_text() + result.stdout + result.stderr)
        self.assertIn("Checks passed / judged", page)
        self.assertEqual(len(self.generations), 4)
        self.assertEqual(len(self.judgments), 2)
        self.assertEqual(len(data["runs"]), 4)
        self.assertEqual(len(list((self.out / "videos").glob("*.mp4"))), 4)
        for i, run in enumerate(data["runs"]):
            model = run["system"]
            case = data["cases"][i // 2]
            self.assertEqual(self.generations[i], ("/generate", "Bearer dummy-generator",
                             {"model": model, "prompt": case["prompt"], "resolution": "400x300",
                              "duration_seconds": 6, "audio": False}))
            video = self.out / run["video"]
            self.assertEqual(video.read_bytes(), self.clips[model])
            verify_video(self, video)
            self.assertIn(f'src="{run["video"]}"', page)
            self.assertEqual(set(run["evidence"].values()), {"0s: " + model.split("/")[1]})
            self.assertEqual(set(run["checks"].values()), {run["judge_label"] == "A"})
        for path, auth, payload in self.judgments:
            self.assertEqual((path, auth), ("/v1/chat/completions", "Bearer dummy-judge"))
            self.assertEqual(payload["model"], "fake-vision")
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            content = payload["messages"][1]["content"]
            self.assertEqual(len(content), 25)
            for model in self.clips:
                self.assertNotIn(model, json.dumps(payload["messages"]))
            for i in range(12):
                self.assertTrue(content[1 + i*2]["text"].startswith("AB"[i//6] + " frame"))
                url = content[2 + i*2]["image_url"]["url"]
                self.assertTrue(url.startswith("data:image/jpeg;base64,/9j/"))
        self.assertEqual({r["verdict"] for r in data["reviews"]}, {"G", "B"})
        for i, review in enumerate(data["reviews"]):
            self.assertEqual(review["verdict"], "G" if data["runs"][2*i]["judge_label"] == "A" else "B")
        for command in ("summarize", "motion-report"):
            stats = json.loads(cli(command, bundle).stdout)
            self.assertEqual(stats["all"]["gsb"]["counts"], {"G": 1, "S": 0, "B": 1})

    def test_http_generation_failure_skips_judge(self):
        self.clips["fake/blue"] = None
        self.invoke(1, "--generator-url", self.generator)
        data = json.loads((self.out / "results.json").read_text())
        self.assertEqual(len(self.generations), 2)
        self.assertFalse(self.judgments)
        self.assertEqual(data["reviews"], [])
        self.assertEqual(data["runs"][0]["status"], "success")
        self.assertEqual(data["runs"][1]["failure_stage"], "generation")
        self.assertIn("generation: HTTP Error 503", (self.out / "report.html").read_text())

    def test_partial_missing_and_failed_reviews_do_not_vote(self):
        dirs = [self.root / color for color in ("red", "blue")]
        for folder, clip in zip(dirs, self.clips.values()):
            folder.mkdir()
            for i in range(1, 8):
                if folder == dirs[1] and i == 6:
                    continue
                (folder / f"motion-{i:02d}.mp4").write_bytes(b"broken" if i == 7 else clip)
        self.invoke(7, "--candidate-dir", dirs[0], "--baseline-dir", dirs[1])
        self.assertFalse(self.generations)
        self.assertEqual(len(self.judgments), 5)
        bundle = self.out / "results.json"
        data = json.loads(bundle.read_text())
        self.assertEqual([r["case_id"] for r in data["reviews"]], ["motion-01", "motion-02", "motion-05"])
        self.assertEqual(data["reviews"][-1]["verdict"], "S")
        self.assertTrue(any(None in r["checks"].values() for r in data["runs"][4:6]))
        self.assertEqual(data["runs"][10]["status"], "success")
        self.assertEqual(data["failure_reasons"]["fake/blue"], {
            "judge: judge returned malformed criteria": 1, "media: missing or empty MP4": 1,
            "media: undecodable MP4 or no video frames": 1})
        page = (self.out / "report.html").read_text()
        self.assertIn("media: missing or empty MP4</th><td>0</td><td>1</td>", page)
        self.assertEqual(page.count("GSB: unjudged"), 4)
        stats = json.loads(cli("summarize", bundle).stdout)
        self.assertEqual(stats["all"]["gsb"]["judged_pairs"], 3)


if __name__ == "__main__":
    unittest.main()
