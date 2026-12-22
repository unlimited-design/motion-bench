"""Import a paired-video comparison export without reading or copying any media."""

from .core import array, mapping, require, text, validated


VIDEO_STATUSES = {
    "verified": "success",
    "done": "pending",  # Output exists but hasn't been verified.
    "queued": "pending",
    "submitting": "pending",
    "submitted": "pending",
    "running": "pending",
    "previous": "pending",
    "failed": "failed",
    "invalid": "invalid",
    "timeout": "timeout",
}

TRACKS = {
    "HUM": "human_motion", "ANI": "animal_motion", "OBJ": "object_motion",
    "SCI": "science", "PIC": "storybook",
}

INPUT_TYPES = {"image_query": "image_query", "text": "text"}


def read_checks(items):
    checks = {}
    for item in array(items):
        item = mapping(item)
        check = text(item.get("check"))
        require(check not in checks, f"duplicate video criterion: {check}")
        value = item.get("passed")
        require(value is None or type(value) is bool or (type(value) is int and value in (0, 1)),
                f"invalid video criterion: {check}")
        checks[check] = None if value is None else bool(value)
    return checks


def from_comparison(rows, *, review_mode="fixed"):
    require(review_mode in {"fixed", "blind"}, "review_mode must be fixed or blind")
    bundle = {"version": 1, "systems": ["candidate", "baseline"],
              "comparison": ["candidate", "baseline"], "repetitions": 1,
              "cases": [], "runs": [], "reviews": [], "review_mode": review_mode}
    revisions = set()
    for row in array(rows):
        row = mapping(row)
        key = text(row.get("id"))
        revision = row.get("our_revision")
        revisions.add(text(revision) if revision is not None else None)
        baseline_checks = read_checks(row.get("gpt_rubric"))
        bundle["cases"].append({"id": key, "group": row.get("category", "video"),
                                "checks": list(baseline_checks),
                                "track": TRACKS.get(key.partition("-")[0], "unspecified"),
                                "difficulty": text(row.get("difficulty", "unspecified")),
                                "input_type": INPUT_TYPES.get(row.get("input_type"), "unspecified")})
        # A visible previous video is never credited to the current execution.
        candidate_source = row.get("rerun_status", row.get("our_status"))
        require(text(candidate_source) in VIDEO_STATUSES, f"{key}: unknown video status {candidate_source}")
        candidate_status = VIDEO_STATUSES[candidate_source]
        require(candidate_status != "success" or (row.get("our_video") and row.get("our_status") == "verified"
                                                  and not row.get("fallback_revision")),
                f"{key}: a verified current video is missing")
        baseline_status = "success" if row.get("gpt_video") else "pending"
        candidate_review = row.get("ours")
        # In the legacy export, presence of a blind reference also marks the
        # candidate rubric as coming from that same blind review session.
        reference = row.get("blind_reference")
        has_blind_review = review_mode == "blind" and reference is not None
        if has_blind_review:
            blind_checks = read_checks(mapping(reference).get("rubric"))
            require(blind_checks.keys() == baseline_checks.keys(), f"{key}: blind rubric differs from frozen rubric")
        a = {"case_id": key, "system": "candidate", "repeat": 1, "status": candidate_status}
        b = {"case_id": key, "system": "baseline", "repeat": 1, "status": baseline_status}
        if candidate_status == "success":
            if candidate_review is not None and (review_mode == "fixed" or has_blind_review):
                a["checks"] = read_checks(mapping(candidate_review).get("rubric"))
            seconds = (row.get("our_timing") or {}).get("wall_seconds")
            if seconds is not None:
                a["latency"] = {"seconds": seconds, "basis": "job_wall_time"}
        elif row.get("rerun_failure_stage") and candidate_status in {"failed", "timeout", "invalid"}:
            a["failure_stage"] = row["rerun_failure_stage"]
        if baseline_status == "success":
            if review_mode == "fixed":
                b["checks"] = baseline_checks
            elif has_blind_review:
                b["checks"] = blind_checks
            seconds = (row.get("gpt_timing") or {}).get("stage_sum_seconds")
            if seconds is not None:
                b["latency"] = {"seconds": seconds, "basis": "model_plus_successful_render"}
        bundle["runs"].extend([a, b])
        verdict = row.get("blind_gsb" if review_mode == "blind" else "gsb")
        if verdict is not None:
            if review_mode == "blind":
                require(has_blind_review and candidate_review is not None, f"{key}: blind verdict has no paired blind rubric")
            bundle["reviews"].append({"case_id": key, "repeat": 1, "verdict": verdict})
    require(len(revisions) <= 1, "video export mixes candidate revisions; use a single snapshot")
    validated(bundle)
    return bundle
