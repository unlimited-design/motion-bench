"""Runnable offline motion benchmark and safe, local report generation."""
import argparse
import base64
from collections import Counter
import html
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import quote
import urllib.request

from .motion import motion_summary
from .sampling import BAD_MEDIA, DEFAULT_FRAMES, MAX_DECODED, MAX_FRAMES, sample_frames as _frames
from .scenes import scene_cases

DATASETS = ("motion40", "motion-scenes40")


# Three observable clauses per shot. The waypoints and special scenes below
# are local demo instructions, never sent as part of a generation request.
MOTIONS = (
    ("dot", "timing", "LCCL", "A dot moves right from the left side", "pauses at center", "returns to its starting point"),
    ("circle", "timing", "BTTB", "A small circle rises vertically", "pauses at the top", "falls back to its start"),
    ("square", "trajectory", "19", "A square starts at top left", "moves diagonally down-right without resizing", "ends at bottom right"),
    ("triangle", "trajectory", "spin", "An upright triangle stays centered", "turns clockwise through one full rotation", "finishes upright"),
    ("pair", "object_coordination", "approach", "Two circles start on opposite sides", "move horizontally toward one another", "stop with a small visible gap"),
    ("dot", "trajectory", "7T97", "A dot starts at bottom left", "visits top center then bottom right along straight lines", "closes the triangle at bottom left"),
    ("circle", "trajectory", "orbit", "A circle starts above center", "makes one smooth clockwise loop around center", "returns to the top of the loop"),
    ("square", "contact_physics", "LWL", "A square slides right from the left", "bounces once off the right frame edge", "returns to the left"),
    ("dot", "timing", "ease", "A dot starts slowly on the left", "accelerates horizontally to the right", "gradually slows to a stop on the right"),
    ("occlusion", "spatial_continuity", "LR", "A circle starts left of a fixed orange square", "passes fully behind the square", "reappears on the right"),
    ("square", "trajectory", "137", "A square starts at top left", "slides along the top to the right", "cuts diagonally to bottom left"),
    ("circle", "trajectory", "731", "A circle starts at bottom left", "crosses diagonally to top right", "moves left along the top"),
    ("dot", "trajectory", "LBR", "A dot starts at mid-left", "descends diagonally to bottom center", "ascends diagonally to mid-right"),
    ("square", "trajectory", "RTL", "A square starts at mid-right", "climbs diagonally to top center", "descends diagonally to mid-left"),
    ("circle", "timing", "TTB", "A circle starts at top center", "holds still for half the shot", "drops vertically to bottom center"),
    ("dot", "timing", "RLL", "A dot starts at mid-right", "moves left across the frame in the first half", "holds still at mid-left for the second half"),
    ("circle", "contact_physics", "BUB", "A circle rises from bottom center", "touches the ceiling once", "rebounds straight down to its start"),
    ("square", "contact_physics", "RER", "A square moves left from mid-right", "touches the left frame edge once", "reverses back to mid-right"),
    ("dot", "trajectory", "C3C", "A dot starts centered", "travels diagonally to top right", "retraces the line to center"),
    ("square", "trajectory", "79C", "A square starts at bottom left", "moves horizontally to bottom right", "ends with a diagonal move to center"),
    ("circle", "trajectory", "13971", "A circle starts at top left", "traces the top then right sides of a rectangle", "closes it via bottom left"),
    ("square", "trajectory", "97319", "A square starts at bottom right", "slides left then diagonally to top right", "goes left then diagonally to its start"),
    ("dot", "trajectory", "TRBLT", "A dot starts at top center", "draws a clockwise diamond via right then bottom", "returns to the top via the left"),
    ("circle", "trajectory", "BLTRB", "A circle starts at bottom center", "travels to mid-left then top center", "returns via mid-right to bottom center"),
    ("square", "trajectory", "1C3C9", "A square starts at top left", "visits center then top right", "retraces to center and stops at bottom right"),
    ("dot", "timing", "7CC33", "A dot climbs from bottom left to center", "pauses there before climbing to top right", "holds at top right"),
    ("circle", "timing", "LCLCR", "A circle moves from left to center", "reverses back to the left", "crosses through center to the right"),
    ("square", "contact_physics", "TFTFT", "A square drops from top center", "bounces twice off the floor", "finishes back at top center"),
    ("circle", "contact_physics", "CWEW", "A circle starts at center", "touches the right then left frame edges", "stops touching the right edge"),
    ("dot", "trajectory", "1379", "A dot slides across the top from left to right", "cuts diagonally to bottom left", "slides right along the bottom"),
    ("square", "trajectory", "71TBC", "A square climbs the left side", "travels right to top center then down to bottom center", "rises to the middle"),
    ("circle", "timing", "9BB77T", "A circle slides left from bottom right and pauses at bottom center", "continues left and pauses at bottom left", "climbs diagonally to top center"),
    ("dot", "trajectory", "CL1TCR", "A dot moves from center to mid-left", "goes up to top left then right to top center", "drops to center then moves right"),
    ("square", "timing", "11CCTT", "A square waits at top left", "moves diagonally to center and waits", "climbs to top center and waits again"),
    ("circle", "trajectory", "T7R1B", "A circle descends from top center to bottom left", "moves to mid-right then top left", "ends at bottom center"),
    ("dot", "contact_physics", "CLUWR", "A dot moves from center to mid-left", "touches the top then right frame edges", "backs away slightly to mid-right"),
    ("square", "trajectory", "3TBC1", "A square moves left from top right to top center", "drops to bottom center and reverses to center", "ends diagonally at top left"),
    ("circle", "trajectory", "C9C7C", "A circle leaves center for bottom right", "returns through center to bottom left", "climbs back to center"),
    ("dot", "timing", "RRTLLB", "A dot waits at mid-right", "moves via top center to mid-left and pauses", "descends to bottom center"),
    ("square", "contact_physics", "CEUWFC", "A square starts at center", "touches left, top, right and bottom edges in order", "moves straight up to center"),
)


def dataset(name="motion40"):
    if name == "motion-scenes40":
        return scene_cases()
    if name != "motion40":
        raise ValueError(f"unknown dataset: {name}")
    cases = []
    for i, (_, dimension, path, start, motion, end) in enumerate(MOTIONS, 1):
        checks = [start, motion, end]
        difficulty = "hard" if len(path) >= 5 and path != "approach" else "medium"
        if len(path) <= 3 and dimension == "trajectory":
            difficulty = "easy"
        cases.append({
            "id": f"motion-{i:02d}", "group": "object_motion", "track": "object_motion",
            "difficulty": difficulty, "input_type": "text", "dimension": dimension,
            "prompt": f"{start}, {motion}, and {end}. Use blue moving shapes on a plain light background; keep the camera fixed.",
            "checks": checks,
        })
    return cases


# Screen grid: 1/3/7/9 are inset corners, W/E/U/F touch the four walls.
POINTS = {"1": (50, 50), "T": (200, 50), "3": (350, 50),
          "L": (50, 150), "C": (200, 150), "R": (350, 150),
          "7": (50, 250), "B": (200, 250), "9": (350, 250)}


def _demo_frame(case, side, frame):
    kind, _, path, *_ = MOTIONS[int(case["id"].split("-")[1]) - 1]
    t = frame / 60 if frame < 59 else 1
    pixels = bytearray(b"\xf4\xf7\xfb" * (400 * 300))
    blue = b"\x16\x77\xd2" if side == "candidate" else b"\x22\x55\xb0"

    def draw(x, y, radius, square=False, color=blue):
        for dy in range(-radius, radius + 1):
            half = radius if square else math.isqrt(radius**2 - dy**2)
            first = ((round(y) + dy) * 400 + round(x) - half) * 3
            pixels[first:first + (2 * half + 1) * 3] = color * (2 * half + 1)

    if path == "spin":
        vertices = [(200 + 48 * math.sin(math.tau * (t + i / 3)),
                     150 - 48 * math.cos(math.tau * (t + i / 3))) for i in range(3)]
        for y in range(102, 199):
            hits = [round(a + (c-a)*(y-b)/(d-b))
                    for (a, b), (c, d) in zip(vertices, vertices[1:] + vertices[:1])
                    if min(b, d) <= y < max(b, d)]
            if hits:
                first = (400 * y + min(hits)) * 3
                width = max(hits) - min(hits) + 1
                pixels[first:first + 3 * width] = blue * width
    elif path == "approach":
        offset = 150 - 120 * min(t * 1.25, 1)
        for x in (200 - offset, 200 + offset):
            draw(x, 150, 18)
    elif path == "orbit":
        draw(200 + 100 * math.sin(math.tau * t), 150 - 100 * math.cos(math.tau * t), 18)
    elif path == "ease":
        draw(50 + 300 * t*t*(3 - 2*t), 150, 12)
    else:
        radius = 12 if kind == "dot" else 18
        points = dict(POINTS, W=(399-radius, 150), E=(radius, 150),
                      U=(200, radius), F=(200, 299-radius))
        progress = t * (len(path) - 1)
        i = min(int(progress), len(path) - 2)
        a, b = points[path[i]], points[path[i+1]]
        x, y = (u + (v-u)*(progress-i) for u, v in zip(a, b))
        draw(x, y, radius, kind == "square")
        if kind == "occlusion":
            draw(200, 150, 44, True, b"\xe8\x75\x22")
    return pixels


def _render(case, side, path):
    path.mkdir(parents=True, exist_ok=True)
    target = path / f"{case['id']}-{side}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", "400x300", "-r", "10", "-i", "pipe:0", "-an", "-c:v", "libx264",
                    "-threads", "2", "-pix_fmt", "yuv420p", str(target)],
                   input=b"".join(_demo_frame(case, side, i) for i in range(60)), check=True, timeout=60)
    return target


def _generate(case, model, target, args):
    key = os.environ.get(args.generator_key_env)
    if not key:
        raise RuntimeError(f"missing generator key environment variable {args.generator_key_env}")
    request = urllib.request.Request(
        args.generator_url, data=json.dumps({"model": model, "prompt": case["prompt"],
            "duration_seconds": 6, "resolution": "400x300", "audio": False}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "Accept": "video/mp4, application/json"})
    with urllib.request.urlopen(request, timeout=args.timeout) as response:
        body = response.read(128 * 1024 * 1024 + 1)
        if len(body) > 128 * 1024 * 1024:
            raise ValueError("generation response exceeds 128 MiB")
        if response.headers.get_content_type() == "application/json":
            body = base64.b64decode(json.loads(body)["video_base64"], validate=True)
    if not body:
        raise ValueError("empty generation response")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as dest:
        dest.write(body)
    return target


def _judge(case, a, b, args):
    images = []
    for label, frames in (("A", a), ("B", b)):
        for timestamp, frame in frames:
            images.append({"type":"text","text":f"{label} frame at {timestamp} seconds"})
            images.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(frame).decode()}})
    key = os.environ.get(args.api_key_env)
    if not key:
        raise RuntimeError(f"missing API key environment variable {args.api_key_env}")
    payload = {"model":args.judge_model,"temperature":0,"response_format":{"type":"json_object"},
        "messages":[{"role":"system","content":"Blindly compare anonymous A/B videos against criteria. Return JSON only: {\"A\":{\"checks\":{\"criterion\":1},\"evidence\":{\"criterion\":\"time and observation\"}},\"B\":...}. Use every exact criterion as a key in both maps for both sides. Each check must be 1, 0, or null; use null when uncertain."},
                    {"role":"user","content":[{"type":"text","text":case["prompt"]+"\nCriteria: "+json.dumps(case["checks"],ensure_ascii=False)}]+images}]}
    req=urllib.request.Request(args.judge_url.rstrip("/")+"/chat/completions", data=json.dumps(payload).encode(),
        headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=args.timeout) as response:
        text=json.loads(response.read())["choices"][0]["message"]["content"]
    result=json.loads(text)
    verdict=[]
    for label in ("A","B"):
        checks=result[label]["checks"]
        if set(checks) != set(case["checks"]) or any(v is not None and (type(v) is not int or v not in (0,1)) for v in checks.values()):
            raise ValueError("judge returned malformed criteria")
        evidence=result[label].get("evidence")
        if not isinstance(evidence,dict) or set(evidence) != set(case["checks"]) or any(not isinstance(v,str) for v in evidence.values()):
            raise ValueError("judge returned malformed evidence")
        verdict.append(checks)
    return verdict, result


def _report_html(data, dest):
    esc = html.escape
    summary = motion_summary(data)
    names = data["systems"]
    metrics = [summary["all"]["systems"][name] for name in names]
    scores = [m["criteria_on_successful_outputs"] for m in metrics]
    gsb = summary["all"]["gsb"]
    counts = " / ".join(f"{v}: {gsb['counts'][v]}" for v in "GSB")
    verdicts = {r["case_id"]: r["verdict"] for r in data["reviews"]}
    table = [
        ("Decoded videos", [sum(r["system"] == name and "frame_timestamps" in r for r in data["runs"]) for name in names]),
        ("Valid runs / planned", [f"{m['statuses']['success']} / {m['expected_runs']}" for m in metrics]),
        ("Tasks passed", [m["acceptance"]["passed"] for m in metrics]),
        ("Checks passed / judged", [f"{s['passed']} / {s['passed'] + s['failed']}" for s in scores]),
        ("Undecided checks on valid runs", [s["undetermined"] for s in scores]),
    ]
    for field, prefix in (("failure_reasons", ""), ("failed_checks_by_task_dimension", "Failed checks · ")):
        failures = data.get(field, {})
        for reason in sorted({r for counts_by_side in failures.values() for r in counts_by_side}):
            table.append((prefix + reason, [failures[name].get(reason, 0) for name in names]))
    rows = ["<!doctype html><meta charset='utf-8'><title>Motion Bench report</title>",
            "<style>body{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;overflow-wrap:anywhere}"
            "section{display:flex;gap:1rem}section div{flex:1;min-width:0}video,table{width:100%}"
            "article,th,td{border-bottom:1px solid #bbb;padding:.6rem;text-align:left}"
            "pre{white-space:pre-wrap}</style>",
            f'<h1>Motion Bench · {esc(data["mode"])}</h1>',
            f'<p>{esc(data.get("dataset", ""))} · {esc(data.get("sampling", ""))} · '
            f'Frame limit per side: {esc(str(data.get("max_frames", "")))}</p>',
            f'<p>{counts} · Judged: {gsb["judged_pairs"]} / {gsb["expected_pairs"]}</p>',
            "<table><tr><th>Scores and failures by reason</th>" +
            "".join(f"<th>{esc(name)}</th>" for name in names) + "</tr>"]
    for label, values in table:
        rows.append(f"<tr><th>{esc(label)}</th>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>")
    rows.append("</table>")
    for case in data["cases"]:
        cid = case["id"]
        runs = {r["system"]: r for r in data["runs"] if r["case_id"] == cid}
        rows.append(f'<article><h2>{esc(cid)} · {esc(case["prompt"])}</h2>'
                    f'<p>{esc(case.get("track", ""))} · {esc(case.get("difficulty", ""))}</p>'
                    f'<p>GSB: {verdicts.get(cid, "unjudged")}</p><section>')
        for name in names:
            run = runs.get(name, {})
            checks = run.get("checks", {})
            passed = sum(v is True for v in checks.values())
            judged = sum(v is not None for v in checks.values())
            score = f"{passed} / {judged} judged" if judged else "unjudged"
            rows.append(f"<div><b>{esc(name)} · {score}</b>")
            if run.get("video"):
                src = quote(run["video"])
                rows.append(f'<video controls preload="metadata" src="{src}"></video>')
            if run.get("frame_timestamps"):
                stamps = ", ".join(str(t) for t in run["frame_timestamps"])
                rows.append(f"<p>Sampled frames (s): {esc(stamps)}</p>")
            if run.get("status") != "success":
                rows.append(f'<p>{esc(run.get("failure_stage", "missing"))}: {esc(run.get("error", ""))}</p>')
            for check in case["checks"]:
                value = {True: "Pass", False: "Fail", None: "?"}[checks.get(check)]
                evidence = run.get("evidence", {}).get(check, "")
                tags = ", ".join(case.get("check_tags", {}).get(check, []))
                rows.append(f"<p>{value}: {esc(check)}<br><small>{esc(tags)}<br>{esc(evidence)}</small></p>")
            rows.append("</div>")
        rows.append("</section></article>")
    rows.append("<details><summary>Statistics</summary><pre>" +
                esc(json.dumps(summary, ensure_ascii=False, indent=2)) + "</pre></details>")
    with dest.open("x", encoding="utf-8") as out:
        out.write("\n".join(rows))


def _evaluate(case, pair, frames, args, demo, swap):
    if demo:
        for index, run in enumerate(pair):
            run["checks"] = {c: not (index == 1 and i == 1) for i, c in enumerate(case["checks"])}
            run["evidence"] = {c: "Preset demo score, not a visual judgment." for c in case["checks"]}
    else:
        order = (1, 0) if swap else (0, 1)
        for label, index in zip("AB", order):
            pair[index]["judge_label"] = label
        _, result = _judge(case, frames[order[0]], frames[order[1]], args)
        for run in pair:
            side = result[run["judge_label"]]
            run["checks"] = {k: None if v is None else bool(v) for k, v in side["checks"].items()}
            run["evidence"] = side["evidence"]
    if any(None in run["checks"].values() for run in pair):
        return None
    candidate, baseline = (sum(run["checks"].values()) for run in pair)
    return "G" if candidate > baseline else "B" if candidate < baseline else "S"


def _report_error(exc):
    """Keep known diagnostics, never arbitrary paths, URLs or server messages."""
    if isinstance(exc, HTTPError) and type(exc.code) is int:
        return f"HTTP Error {exc.code}"
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "timeout"
    if isinstance(exc, ValueError) and str(exc) in {
        BAD_MEDIA, "missing or empty MP4", "MP4 exceeds 128 MiB",
        "MP4 decode exceeded 60 seconds", f"MP4 exceeds {MAX_DECODED} decoded frames",
        "non-monotonic video timestamps", "generation response exceeds 128 MiB",
        "empty generation response", "judge returned malformed criteria",
        "judge returned malformed evidence",
    }:
        return str(exc)
    if isinstance(exc, RuntimeError) and str(exc).startswith(("missing generator key ", "missing API key ")):
        return "missing service key"
    return "request or processing failed"


def run_main(argv=None):
    p = argparse.ArgumentParser(prog="agent-bench run", description=__doc__)
    p.add_argument("--model",default="candidate"); p.add_argument("--baseline",default="baseline")
    p.add_argument("--dataset", choices=DATASETS, default="motion40")
    p.add_argument("--sampling", choices=("adaptive", "uniform"), default="adaptive")
    p.add_argument("--max-frames", type=int, default=DEFAULT_FRAMES,
                   help=f"JPEG budget per side (2–{MAX_FRAMES}, default {DEFAULT_FRAMES})")
    p.add_argument("--judge",choices=("auto","demo","openai-compatible"),default="auto")
    p.add_argument("--report",choices=("html","json"),default="html"); p.add_argument("--limit",type=int,default=3)
    p.add_argument("--redact-report", action="store_true",
                   help="omit model names, video paths and free-text evidence from JSON and HTML")
    p.add_argument("--out",type=Path,default=Path("reports/motion-bench")); p.add_argument("--candidate-dir",type=Path)
    p.add_argument("--baseline-dir",type=Path); p.add_argument("--judge-url")
    p.add_argument("--judge-model",default=os.environ.get("MOTION_BENCH_JUDGE_MODEL","vision-model"))
    p.add_argument("--api-key-env",default="MOTION_BENCH_API_KEY"); p.add_argument("--timeout",type=float,default=90)
    p.add_argument("--generator-url")
    p.add_argument("--generator-key-env",default="MOTION_BENCH_GENERATOR_KEY")
    args=p.parse_args(argv)
    if not 1 <= args.limit <= 40:
        p.error("--limit must be 1–40")
    if not 2 <= args.max_frames <= MAX_FRAMES:
        p.error(f"--max-frames must be 2–{MAX_FRAMES}")
    if not args.model.strip() or not args.baseline.strip() or args.model == args.baseline:
        p.error("--model and --baseline must be different nonempty labels")
    if bool(args.candidate_dir) != bool(args.baseline_dir):
        p.error("provide both --candidate-dir and --baseline-dir")
    if args.judge == "demo":
        if args.candidate_dir or args.generator_url or args.judge_url:
            p.error("demo cannot be combined with real inputs or service URLs")
    else:
        args.judge_url = args.judge_url or os.environ.get("MOTION_BENCH_JUDGE_URL")
        if not args.candidate_dir:
            args.generator_url = args.generator_url or os.environ.get("MOTION_BENCH_GENERATOR_URL")
    demo = args.judge == "demo" or (args.judge == "auto" and not (
        args.candidate_dir or args.judge_url or args.generator_url))
    if demo and args.dataset == "motion-scenes40":
        p.error("motion-scenes40 has no demo: provide paired local videos or --generator-url and a judge")
    if args.candidate_dir and args.generator_url:
        p.error("choose either local directories or --generator-url")
    if not demo and not (args.judge_url and (args.generator_url or args.candidate_dir)):
        p.error("real mode needs --judge-url and either --generator-url or paired local directories")
    if not shutil.which("ffmpeg"):
        p.error("ffmpeg is required for MP4 rendering and validation")
    cases = dataset(args.dataset)[:args.limit]
    args.out.mkdir(parents=True, exist_ok=True)
    if any(os.path.lexists(args.out / f) for f in ("results.json", "report.html", "videos")):
        p.error(f"refusing to overwrite existing output in {args.out}")
    models = [args.model, args.baseline]
    systems = ["candidate", "baseline"] if args.redact_report else models
    source = "http_generator" if args.generator_url else "local_media"
    data = {"version": 1, "systems": systems, "comparison": systems, "repetitions": 1,
            "dataset": args.dataset, "sampling": args.sampling, "max_frames": args.max_frames,
            "cases": cases, "runs": [], "reviews": [], "review_mode": "preset" if demo else "blind",
            "mode": "DEMO RULES / PRESET SCORES — NOT A REAL EVALUATION" if demo else f"{source} · OpenAI-compatible judge"}
    # Balance both positions, including a random extra position for odd limits.
    rng = random.SystemRandom()
    swaps = [False, True] * (len(cases) // 2)
    if len(cases) % 2:
        swaps.append(rng.choice([False, True]))
    rng.shuffle(swaps)
    for case, swap in zip(cases, swaps):
        pair, frames = [], []
        for name, model, side, directory in zip(systems, models, ("candidate", "baseline"), (args.candidate_dir, args.baseline_dir)):
            started = time.monotonic()
            run = {"case_id": case["id"], "system": name, "repeat": 1}
            pair.append(run)
            stage = "generation" if demo or args.generator_url else "media"
            try:
                if demo:
                    video = _render(case, side, args.out / "videos")
                elif args.generator_url:
                    target = args.out / "videos" / f"{case['id']}-{side}.mp4"
                    video = _generate(case, model, target, args)
                else:
                    video = directory / f"{case['id']}.mp4"
                stage = "media"
                sampled = _frames(video, args.out, args.max_frames, args.sampling)
                frames.append(sampled)
                run["frame_timestamps"] = [t for t, _ in sampled]
                if not args.redact_report:
                    run["video"] = os.path.relpath(video, args.out)
                run.update(status="success",
                           latency={"seconds": round(time.monotonic() - started, 3),
                                    "basis": ("demo_render" if demo else source) + "_to_verified_video"})
            except Exception as exc:
                run.update(status="invalid", failure_stage=stage, error=_report_error(exc))
        data["runs"].extend(pair)
        if all(run["status"] == "success" for run in pair):
            try:
                verdict = _evaluate(case, pair, frames, args, demo, swap)
                if verdict:
                    data["reviews"].append({"case_id": case["id"], "repeat": 1, "verdict": verdict})
            except Exception as exc:
                for run in pair:
                    run.update(status="invalid", failure_stage="judge", error=_report_error(exc))
                    run.pop("checks", None)
                    run.pop("evidence", None)
    if args.redact_report:
        data["mode"] += " (redacted)"
        for run in data["runs"]:
            run.pop("evidence", None)
    data["failure_reasons"] = {
        name: dict(Counter(f"{r['failure_stage']}: {r['error']}" for r in data["runs"]
                           if r["system"] == name and "failure_stage" in r)) for name in systems
    }
    dimensions = {case["id"]: case["dimension"] for case in cases}
    data["failed_checks_by_task_dimension"] = {
        name: dict(Counter(dimensions[r["case_id"]] for r in data["runs"] if r["system"] == name
                           for value in r.get("checks", {}).values() if value is False)) for name in systems
    }
    json_path = args.out / "results.json"
    with json_path.open("x", encoding="utf-8") as dest:
        json.dump(data, dest, ensure_ascii=False, indent=2)
    if args.report=="html": _report_html(data,args.out/"report.html")
    print(f"{data['mode']}\nJSON: {json_path}\nReport: {args.out/'report.html' if args.report=='html' else json_path}")
    return 0
