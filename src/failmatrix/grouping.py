"""Group exact, supported failure fingerprints within one current PR revision."""

import hashlib
import json
import re
from dataclasses import dataclass, field

from failmatrix.classification import Classification, classify_log, failure_frame
from failmatrix.github import FAILED, Evidence, Job
from failmatrix.security import REDACTED

_SHA = re.compile(r"[0-9a-f]{40}", re.IGNORECASE)
_SOURCE_DIAGNOSTIC = re.compile(r"^(?:[A-Za-z]:)?[\w./\\-]+\.\w+(?::\d+|\(\d+,\d+\))")
_PYTHON_FILE = re.compile(r'^File "([^"]+)", line \d+')
_JS_FILE = re.compile(r"([^\s(]+\.[\w]+):\d+:\d+\)?$")
_SUMMARY_ONLY = re.compile(r"^(?:--- FAIL:|FAIL(?:ED)?:?|ERROR\s+\S+::|[●✕])(?:\s|$)")
JobKey = tuple[int, int, int]


@dataclass(frozen=True)
class Revision:
    repository: str
    pr_number: int
    head_sha: str


@dataclass(frozen=True)
class Occurrence:
    run_id: int
    attempt: int
    job_id: int
    job_name: str | None
    runner_labels: tuple[str, ...]
    workflow_id: int | None
    workflow_name: str | None
    workflow_url: str | None
    run_url: str
    attempt_url: str
    job_url: str
    head_sha: str | None
    evidence_status: str
    category: str | None
    failed_step: str | None
    evidence_excerpt: str | None
    test_id: str | None = None


@dataclass
class FailureGroup:
    group_id: str
    fingerprint: str
    category: str
    occurrence_count: int = 0
    occurrences: list[Occurrence] = field(default_factory=list)


@dataclass(frozen=True)
class UngroupedFailure:
    reason: str
    occurrence: Occurrence


@dataclass(frozen=True)
class Grouping:
    revision: Revision | None
    occurrence_count: int
    unique_failure_count: int
    ungrouped_occurrence_count: int
    groups: list[FailureGroup]
    ungrouped: list[UngroupedFailure]


def _sha(value: object) -> str | None:
    return value.lower() if isinstance(value, str) and _SHA.fullmatch(value) else None


def classify_job(job: Job) -> Classification:
    step = next(
        (
            item["name"]
            for item in job.metadata.get("steps") or []
            if item.get("conclusion") in {"failure", "timed_out"} and item.get("name")
        ),
        None,
    )
    return classify_log(
        job.log,
        job.log_status,
        step,
        failed_step_only=job.log_scope == "failed_step",
    )


def _supported(classification: Classification) -> bool:
    message = classification.message
    if not message or _SUMMARY_ONLY.match(message):
        return False
    if any(
        REDACTED in value
        for value in (message, *classification.test_ids, *classification.stack_trace)
    ):
        return False
    if (
        classification.exception_type
        and message.rstrip(":") == classification.exception_type
    ):
        return False

    test_id = classification.primary_test_id or ""
    if "::" in test_id or re.fullmatch(r"\S+ \([\w.]+\)", test_id):
        return True
    if _SOURCE_DIAGNOSTIC.match(message):
        return True

    frame = failure_frame(classification.stack_trace)
    location = _PYTHON_FILE.match(frame) or _JS_FILE.search(frame)
    if location is None:
        return False
    path = location[1].replace("\\", "/").casefold()
    return not path.startswith(("node:", "<")) and not any(
        part in {"site-packages", "node_modules", "dist-packages"}
        for part in path.split("/")
    )


def _group_id(scope: list[str | int], fingerprint: str) -> str:
    key = [*scope, fingerprint]
    encoded = json.dumps(key, separators=(",", ":")).encode("ascii")
    return "failure-" + hashlib.sha256(encoded).hexdigest()


def group_failures(evidence: Evidence) -> tuple[Grouping, dict[JobKey, Classification]]:
    """Classify each failed job once and retain membership and source evidence."""
    pr = evidence.pull_request or {}
    head = _sha((pr.get("head") or {}).get("sha"))
    pr_number = pr.get("number")
    revision = (
        Revision(evidence.target.repository.casefold(), pr_number, head)
        if head and isinstance(pr_number, int) and pr_number > 0
        else None
    )
    merge = _sha(pr.get("merge_commit_sha"))
    root = f"https://github.com/{evidence.target.repository}/actions/runs"

    classifications: dict[JobKey, Classification] = {}
    grouped: dict[str, FailureGroup] = {}
    ungrouped: list[UngroupedFailure] = []
    for run in sorted(evidence.runs, key=lambda item: item.metadata["id"]):
        run_id = run.metadata["id"]
        run_sha = _sha(run.metadata.get("head_sha"))
        run_url = run.metadata.get("html_url") or f"{root}/{run_id}"
        refs = run.metadata.get("pull_requests") or []
        belongs_to_pr = not refs or any(ref.get("number") == pr_number for ref in refs)
        for attempt in sorted(run.attempts, key=lambda item: item.number):
            attempt_sha = _sha(attempt.metadata.get("head_sha"))
            same_revision = (
                revision is not None
                and belongs_to_pr
                and attempt_sha is not None
                and attempt_sha == run_sha
                and attempt_sha in {head, merge}
            )
            standalone = (
                revision is None
                and evidence.target.kind == "run"
                and run_id == evidence.target.number
                and attempt_sha is not None
                and attempt_sha == run_sha
            )
            for job in sorted(attempt.jobs, key=lambda item: item.metadata["id"]):
                if job.log_status == "not_requested" and not (
                    job.metadata.get("status") == "completed"
                    and job.metadata.get("conclusion") in FAILED
                ):
                    continue
                job_id = job.metadata["id"]
                key = (run_id, attempt.number, job_id)
                if key in classifications:
                    continue
                result = classify_job(job)
                classifications[key] = result
                occurrence = Occurrence(
                    run_id=run_id,
                    attempt=attempt.number,
                    job_id=job_id,
                    job_name=job.metadata.get("name"),
                    runner_labels=tuple(job.metadata.get("labels") or ()),
                    workflow_id=run.metadata.get("workflow_id"),
                    workflow_name=run.metadata.get("name"),
                    workflow_url=run.metadata.get("workflow_url"),
                    run_url=run_url,
                    attempt_url=f"{root}/{run_id}/attempts/{attempt.number}",
                    job_url=job.metadata.get("html_url")
                    or f"{root}/{run_id}/job/{job_id}",
                    head_sha=attempt_sha,
                    evidence_status=result.evidence_status,
                    category=result.category,
                    failed_step=result.failed_step,
                    evidence_excerpt=result.message[:600] if result.message else None,
                    test_id=result.primary_test_id,
                )
                if result.evidence_status != "downloaded":
                    reason = result.evidence_status
                elif result.category == "unknown":
                    reason = "unknown_failure"
                elif (
                    not result.category
                    or not result.fingerprint
                    or not _supported(result)
                ):
                    reason = "insufficient_evidence"
                elif not (same_revision or standalone):
                    reason = "unverified_revision"
                else:
                    group = grouped.get(result.fingerprint)
                    if group is None:
                        scope: list[str | int] = (
                            [revision.repository, revision.pr_number, revision.head_sha]
                            if revision is not None
                            else [
                                evidence.target.repository.casefold(),
                                "run",
                                run_id,
                                run_sha or "",
                            ]
                        )
                        group = FailureGroup(
                            _group_id(scope, result.fingerprint),
                            result.fingerprint,
                            result.category,
                        )
                        grouped[result.fingerprint] = group
                    group.occurrences.append(occurrence)
                    group.occurrence_count += 1
                    continue
                ungrouped.append(UngroupedFailure(reason, occurrence))
    report = Grouping(
        revision,
        len(classifications),
        len(grouped),
        len(ungrouped),
        sorted(grouped.values(), key=lambda group: group.group_id),
        ungrouped,
    )
    return report, classifications
