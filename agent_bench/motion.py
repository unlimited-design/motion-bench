"""Motion benchmark diagnostics over frozen, human-tagged video criteria."""

from collections import Counter, defaultdict

from .core import array, mapping, names, ratio, require, summarize, text, validated


DIMENSIONS = (
    "articulation", "trajectory", "timing", "contact_physics", "object_coordination",
    "spatial_continuity", "identity_consistency", "camera", "state_transition", "explanation",
)
FACETS = ("track", "difficulty", "input_type")


def rubric_template(data):
    """Create an editable local rubric; tags are intentionally not inferred from prose."""
    _, _, cases, _, _, _ = validated(data)
    return {"version": 1, "cases": {k: {c: [] for c in case["checks"]} for k, case in cases.items()}}


def rubric_tags(rubric, cases):
    if rubric is None:
        return {}
    rubric = mapping(rubric)
    require(type(rubric.get("version")) is int and rubric["version"] == 1, "motion rubric version must be 1")
    tagged = {}
    for case_id, checks in mapping(rubric.get("cases")).items():
        require(case_id in cases, f"motion rubric names an unknown case: {case_id}")
        for check, values in mapping(checks).items():
            require(check in cases[case_id]["checks"], f"{case_id}: motion rubric check differs from frozen input")
            values = array(values)
            if values:
                values = names(values)
                require(set(values) <= set(DIMENSIONS), f"{case_id}: unknown motion dimension")
                tagged[case_id, check] = values
    return tagged


def motion_summary(data, *, rubric=None, tracks=()):
    systems, repeats, cases, runs, pair, _ = validated(data)
    if rubric is None:
        rubric = {"version": 1, "cases": {key: case["check_tags"] for key, case in cases.items()
                                         if "check_tags" in case}}
    tags = rubric_tags(rubric, cases)
    available = {text(c.get("track", "unspecified")) for c in cases.values()}
    require(set(tracks) <= available, "requested track not present in benchmark")
    selected = {key: case for key, case in cases.items()
                if not tracks or case.get("track", "unspecified") in tracks}
    filtered = dict(data, cases=list(selected.values()),
                    runs=[r for r in data["runs"] if r["case_id"] in selected],
                    reviews=[r for r in data.get("reviews", []) if r["case_id"] in selected])
    result = summarize(filtered, facets=FACETS)
    result["review_mode"] = data.get("review_mode", "unspecified")
    groups = defaultdict(list)
    untagged = 0
    for case, spec in selected.items():
        for check in spec["checks"]:
            dims = tags.get((case, check), [])
            if not dims:
                untagged += 1
            for dim in dims:
                groups[dim].append((case, check))

    result["motion"] = {
        "criteria": sum(len(c["checks"]) for c in selected.values()),
        "untagged_criteria": untagged,
        "dimensions": {dim: dimension_metrics(groups[dim], systems, runs, pair, repeats) for dim in DIMENSIONS},
    }
    return result


def dimension_metrics(checks, systems, runs, pair, repeats):
    counts = {system: Counter() for system in systems}
    matches = Counter()
    for case, check in checks:
        for repeat in range(1, repeats + 1):
            values = {}
            for system in systems:
                run = runs.get((case, system, repeat), {})
                if run.get("status") != "success":
                    counts[system]["no_verified_video"] += 1
                    continue
                value = run.get("checks", {}).get(check)
                counts[system][{True: "passed", False: "failed", None: "undetermined"}[value]] += 1
                if value is not None:
                    values[system] = value
            if pair and all(system in values for system in pair):
                matches[values[pair[0]], values[pair[1]]] += 1
    expected = len(checks) * repeats
    result = {"criteria": len(checks), "expected_checks_per_system": expected, "systems": {}}
    for system, count in counts.items():
        judged = count["passed"] + count["failed"]
        result["systems"][system] = {
            **{k: count[k] for k in ("passed", "failed", "undetermined", "no_verified_video")},
            "judged_coverage": ratio(judged, expected),
            "pass_rate_judged": ratio(count["passed"], judged),
        }
    if pair:
        n = sum(matches.values())
        only_candidate, only_baseline = matches[True, False], matches[False, True]
        result["paired_checks"] = {
            "judged": n, "coverage": ratio(n, expected),
            "both_pass": matches[True, True], "both_fail": matches[False, False],
            "candidate_only_pass": only_candidate, "baseline_only_pass": only_baseline,
            "candidate_minus_baseline_pass_rate": ratio(only_candidate - only_baseline, n),
        }
    return result
