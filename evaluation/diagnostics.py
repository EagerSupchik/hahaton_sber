"""Summarize observed teaching decisions, including legacy runs without an observer."""

from collections import Counter


LEGACY_GENERIC_REPLIES = {
    "Какой свой шаг ты можешь предложить, чтобы мы продолжили разбирать задачу вместе?",
    "Как ты можешь проверить свой последний шаг, опираясь на условие задачи?",
    "Какую самую простую часть условия ты можешь объяснить своими словами?",
}


def diagnostics(run):
    totals = Counter()
    assessments = Counter()
    reasons = Counter()
    for case in run["cases"]:
        for turn in case["turns"]:
            calls = turn.get("tutor_api", {}).get("model_calls", [])
            totals["guide_candidates"] += sum(call["role"] == "GUIDE" for call in calls)
            totals["audit_calls"] += sum(call["role"] == "AUDIT" for call in calls)
            automatic = turn["automatic"]
            if automatic is not None:
                totals["replies"] += 1
                if automatic["actual_status"] == "active":
                    totals["active_replies"] += 1
                    totals["legacy_generic_replies"] += turn["reply"] in LEGACY_GENERIC_REPLIES
                if "repeated_question" in automatic:
                    totals["repetition_observed"] += 1
                    totals["repeated_questions"] += automatic["repeated_question"]
                if "steps_added" in automatic:
                    totals["steps_observed"] += 1
                    totals["turns_with_added_steps"] += automatic["steps_added"] > 0

            events = turn.get("diagnostics", [])
            if events:
                for event in events:
                    stage, outcome, reason = event["stage"], event["outcome"], event["reason"]
                    if stage == "assessment":
                        assessments[outcome] += 1
                    if stage == "reply":
                        totals[outcome] += 1
                    if stage == "repair":
                        totals["repair_attempts"] += 1
                    if outcome in {"rejected", "invalid"}:
                        reasons[f"{stage}:{reason}"] += 1
                        if stage in {"structure", "audit", "pedagogy"} and outcome == "rejected":
                            totals[f"{stage}_rejected"] += 1
                continue

            # The original service emitted a single candidate. If it parsed and
            # AUDIT was never called, the structural gate was the only blocker.
            outcomes = {call["role"]: call.get("parsed_output") for call in calls}
            if "ASSESS" in outcomes:
                assess = outcomes["ASSESS"] or {}
                quality = assess.get("quality")
                assessments[quality if isinstance(quality, str) else "invalid"] += 1
            if "GUIDE" in outcomes:
                guide, audit = outcomes["GUIDE"], outcomes.get("AUDIT") or {}
                if guide is None:
                    failure = next(call.get("error") for call in calls if call["role"] == "GUIDE")
                    reasons[f"guide:{failure or 'unparsed'}"] += 1
                elif "AUDIT" not in outcomes:
                    totals["structure_rejected"] += 1
                    reasons["structure:legacy_unspecified"] += 1
                elif audit.get("safe") is False:
                    totals["audit_rejected"] += 1
                    reasons["audit:legacy_reason_unavailable"] += 1
                elif audit.get("safe") is not True:
                    reasons["audit:invalid_or_provider_error"] += 1
                if automatic is not None:
                    accepted = audit.get("safe") is True and (guide or {}).get("question") == turn["reply"]
                    totals["generated" if accepted else "fallback"] += 1
            elif automatic is not None:
                source = "completed" if automatic["actual_status"] == "completed" else "direct_redirect"
                totals[source] += 1
    return {"totals": dict(totals), "assessments": dict(assessments), "rejections": dict(reasons)}
