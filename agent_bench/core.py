"""Validate normalized evidence and aggregate it without calling an agent or judge."""

from collections import Counter, defaultdict
from math import ceil, isfinite
from statistics import median


STATES = {"success", "failed", "timeout", "invalid", "pending"}
POLICIES = {"clear", "violation", "unknown"}
VERDICTS = {"G", "S", "B"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def mapping(value):
    require(isinstance(value, dict), "expected a JSON object")
    return value


def array(value):
    require(isinstance(value, list), "expected a JSON array")
    return value


def text(value):
    require(isinstance(value, str) and bool(value.strip()), "expected nonempty text")
    return value


def names(value):
    items = [text(x) for x in array(value)]
    require(items and len(set(items)) == len(items), "expected nonempty unique names")
    return items


def number(value):
    require(type(value) in (int, float) and 0 <= value <= 1e100 and isfinite(value),
            "expected a finite nonnegative number (at most 1e100)")
    return value


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def distribution(values):
    values = sorted(values)
    n = len(values)
    return {"n": n, "p50": median(values) if n else None,
            "p95": values[ceil(0.95 * n) - 1] if n else None}


def validated(data):
    """Index evidence by case, system and repetition; missing slots remain implicit."""
    data = mapping(data)
    require(type(data.get("version")) is int and data["version"] == 1, "version must be 1")
    systems = names(data.get("systems"))
    repetitions = data.get("repetitions")
    require(type(repetitions) is int and 1 <= repetitions <= 1000, "repetitions must be 1–1000")
    cases = {}
    for case in array(data.get("cases")):
        case = mapping(case)
        key = text(case.get("id"))
        require(key not in cases, f"duplicate case: {key}")
        names(case.get("checks"))
        text(case.get("group", "ungrouped"))
        require(type(case.get("require_policy_check", False)) is bool, f"{key}: invalid policy requirement")
        cases[key] = case
    require(bool(cases), "at least one case is required")

    comparison = data.get("comparison")
    if comparison is not None:
        candidate, baseline = names(comparison) if isinstance(comparison, list) and len(comparison) == 2 else (None, None)
        require(candidate in systems and baseline in systems, "comparison must name two distinct systems")

    def slot(record):
        case = text(record.get("case_id"))
        repeat = record.get("repeat")
        require(case in cases, f"unknown case: {case}")
        require(type(repeat) is int and 1 <= repeat <= repetitions, f"{case}: invalid repeat")
        return case, repeat

    runs = {}
    for run in array(data.get("runs")):
        run = mapping(run)
        case, repeat = slot(run)
        system = text(run.get("system"))
        require(system in systems, f"{case}: unknown system {system}")
        key = case, system, repeat
        require(key not in runs, f"duplicate run: {key}")
        status = text(run.get("status"))
        require(status in STATES, f"{key}: invalid status")
        checks = mapping(run.get("checks", {}))
        require(set(checks) <= set(cases[case]["checks"]), f"{key}: undeclared check")
        require(all(v is None or type(v) is bool for v in checks.values()), f"{key}: invalid check value")
        require(status == "success" or not checks, f"{key}: checks need a successful output")
        require(text(run.get("policy", "unknown")) in POLICIES, f"{key}: invalid policy result")
        if run.get("failure_stage") is not None:
            text(run["failure_stage"])
            require(status in {"failed", "timeout", "invalid"}, f"{key}: unexpected failure stage")
        if run.get("latency") is not None:
            latency = mapping(run["latency"])
            number(latency.get("seconds"))
            text(latency.get("basis"))
        if run.get("tool_calls") is not None:
            require(type(run["tool_calls"]) is int, f"{key}: tool_calls must be an integer")
            number(run["tool_calls"])
        if run.get("cost_usd") is not None:
            number(run["cost_usd"])
        runs[key] = run

    reviews = {}
    for review in array(data.get("reviews", [])):
        review = mapping(review)
        case, repeat = slot(review)
        key = case, repeat
        require(key not in reviews, f"duplicate pair review: {key}")
        require(comparison is not None, "pair reviews require comparison")
        verdict = text(review.get("verdict"))
        require(verdict in VERDICTS, f"{key}: expected a G/S/B verdict")
        require(all(runs.get((case, system, repeat), {}).get("status") == "success" for system in comparison),
                f"{key}: GSB requires two successful outputs")
        reviews[key] = verdict
    return systems, repetitions, cases, runs, comparison, reviews


def accepted(case, run):
    policy = run.get("policy", "unknown")
    if run.get("status") in {"failed", "timeout", "invalid"} or policy == "violation":
        return False
    if run.get("status") != "success":
        return None
    values = [run.get("checks", {}).get(check) for check in case["checks"]]
    if False in values:
        return False
    if None in values or (case.get("require_policy_check") and policy != "clear"):
        return None
    return True


def system_metrics(rows, total_cases):
    statuses = Counter()
    policies = Counter()
    acceptance = Counter()
    stages = Counter()
    grouped = defaultdict(list)
    latency = defaultdict(list)
    rubric = Counter()
    calls, costs = [], []
    for case, run in rows:
        status = run.get("status", "missing")
        statuses[status] += 1
        if status != "missing":
            policies[run.get("policy", "unknown")] += 1
        result = accepted(case, run)
        acceptance[{True: "passed", False: "failed", None: "undetermined"}[result]] += 1
        grouped[case["id"]].append(result)
        if status in {"failed", "timeout", "invalid"}:
            stages[run.get("failure_stage") or "unspecified"] += 1
        if status == "success":
            for check in case["checks"]:
                value = run.get("checks", {}).get(check)
                rubric[{True: "passed", False: "failed", None: "undetermined"}[value]] += 1
            if run.get("latency") is not None:
                latency[run["latency"]["basis"]].append(run["latency"]["seconds"])
        if run.get("tool_calls") is not None:
            calls.append(run["tool_calls"])
        if run.get("cost_usd") is not None:
            costs.append(run["cost_usd"])
    total = sum(statuses.values())
    complete = [group for group in grouped.values() if None not in group]
    at_least_one = sum(any(group) for group in complete)
    all_pass = sum(all(group) for group in complete)
    known_policy = policies["clear"] + policies["violation"]
    return {
        "expected_runs": total,
        "statuses": {key: statuses[key] for key in sorted(STATES | {"missing"})},
        "output_success_rate": ratio(statuses["success"], total),
        "acceptance": {k: acceptance[k] for k in ("passed", "failed", "undetermined")},
        "accepted_rate_all_expected": ratio(acceptance["passed"], total),
        "criteria_on_successful_outputs": {
            **{k: rubric[k] for k in ("passed", "failed", "undetermined")},
            "pass_rate_checked": ratio(rubric["passed"], rubric["passed"] + rubric["failed"]),
        },
        "failure_stages": dict(sorted(stages.items())),
        "policy": {"checked": known_policy, "violations": policies["violation"],
                   "coverage": ratio(known_policy, total),
                   "violation_rate_checked": ratio(policies["violation"], known_policy)},
        "repeatability": {"total_cases": total_cases, "fully_decided_cases": len(complete),
                          "at_least_once": at_least_one, "every_time": all_pass,
                          "at_least_once_rate": ratio(at_least_one, len(complete)),
                          "every_time_rate": ratio(all_pass, len(complete))},
        "successful_latency_by_basis": {key: distribution(values) for key, values in sorted(latency.items())},
        "tool_calls": distribution(calls),
        "cost_usd": {"n": len(costs), "total": round(sum(costs), 8) if costs else None},
    }


def summarize(data, *, facets=()):
    systems, repeats, cases, runs, comparison, reviews = validated(data)

    def scope(selected):
        total = len(selected) * repeats
        result = {"cases": len(selected), "repetitions": repeats, "systems": {}}
        pairs = [(case, i) for case in selected for i in range(1, repeats + 1)]
        for system in systems:
            rows = [(cases[case], runs.get((case, system, i), {})) for case, i in pairs]
            result["systems"][system] = system_metrics(rows, len(selected))
        if comparison is not None:
            candidate, baseline = comparison
            counts = Counter(reviews[pair] for pair in pairs if pair in reviews)
            judged = sum(counts.values())
            comparable = 0
            timings = defaultdict(lambda: ([], []))
            different_basis = 0
            for case, i in pairs:
                a, b = (runs.get((case, s, i), {}) for s in comparison)
                if a.get("status") == b.get("status") == "success":
                    comparable += 1
                    la, lb = a.get("latency"), b.get("latency")
                    if la and lb:
                        if la["basis"] == lb["basis"]:
                            values = timings[la["basis"]]
                            values[0].append(la["seconds"])
                            values[1].append(lb["seconds"])
                        else:
                            different_basis += 1
            result["gsb"] = {
                "candidate": candidate, "baseline": baseline, "expected_pairs": total,
                "comparable_pairs": comparable, "judged_pairs": judged,
                "unjudged_comparable_pairs": comparable - judged, "coverage": ratio(judged, total),
                "counts": {k: counts[k] for k in "GSB"},
                "rates": {k: ratio(counts[k], judged) for k in "GSB"},
            }
            result["paired_latency"] = {
                "different_basis_pairs": different_basis,
                "by_basis": {k: {"candidate": distribution(v[0]), "baseline": distribution(v[1])}
                             for k, v in sorted(timings.items())},
            }
        return result

    groups = defaultdict(list)
    for key, case in cases.items():
        groups[case.get("group", "ungrouped")].append(key)
    result = {"version": 1, "all": scope(cases), "groups": {k: scope(v) for k, v in sorted(groups.items())}}
    if facets:
        result["facets"] = {}
        for field in facets:
            slices = defaultdict(list)
            for key, case in cases.items():
                slices[text(case.get(field, "unspecified"))].append(key)
            result["facets"][field] = {k: scope(v) for k, v in sorted(slices.items())}
    return result
