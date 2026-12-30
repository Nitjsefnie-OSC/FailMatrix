# FailMatrix

[![PyPI](https://img.shields.io/pypi/v/failmatrix.svg)](https://pypi.org/project/failmatrix/)
[![CI](https://github.com/Mohit-25-tech/FailMatrix/actions/workflows/ci.yml/badge.svg)](https://github.com/Mohit-25-tech/FailMatrix/actions/workflows/ci.yml)

FailMatrix is a Python CLI for triaging failed GitHub Actions checks. Give it a
pull request or workflow URL to see which jobs failed, which failures share
evidence, and whether comparable base-branch checks help explain the result.
It runs locally, uses read-only GitHub access, and keeps links to the original
runs, attempts, and jobs.

**Published release:** [v0.1.2 on PyPI](https://pypi.org/project/failmatrix/0.1.2/)
(2026-12-29). Includes separate counts for failed jobs, failed attempts, and
latest run outcomes, `failed step only` log labels, conflicting format
rejection, chunked-log EOF and step-fallback fixes, reusable workflow
verification, diagnostic accuracy and memory improvements. See the
[changelog](CHANGELOG.md) for release history.

## Quick start

Use Python 3.11+ and [uv](https://docs.astral.sh/uv/). Sign in with
`gh auth login` if you need access to job logs. FailMatrix also accepts
`GH_TOKEN` or `GITHUB_TOKEN`, in that order before the active GitHub CLI login.
Use `--anonymous` to bypass local credentials for public metadata.

```sh
uv tool install failmatrix==0.1.2
failmatrix --version
failmatrix ingest https://github.com/Mohit-25-tech/FailMatrix/pull/23
failmatrix ingest --format markdown https://github.com/pallets/click/actions/runs/48371594464 > report.md
failmatrix ingest --format json https://github.com/pytorch/pytorch/actions/runs/50650811245 > evidence.json
```

The FailMatrix PR is a connectivity check that had zero failed jobs in the
published-wheel audit. The Click and PyTorch examples exercise failure triage
when GitHub still has the logs. Use a PR URL for the current head and available
merge revision, a workflow URL to inspect that run, or append `/attempts/N` to
select one attempt. Supply a PR URL when you want the broadest base comparison.

If you select an earlier attempt, the failed run count still reflects the
latest outcome. FailMatrix only warns about a failed run with no recorded
failed checks when it collected the latest attempt.

## GitHub Action

To generate a report on demand, copy the [manual workflow example](examples/github-action.yml)
into `.github/workflows/` and replace its placeholder ref with a reviewed
commit SHA containing `action.yml`. The action runs on Ubuntu and installs
FailMatrix **0.1.2** from PyPI in a fresh environment.

Supply a GitHub.com PR or workflow run `url` and a read-only `token`. The
example grants `actions: read`, `contents: read`, and `pull-requests: read`.
Use a token authorized for the target repository. The job token is scoped to
the repository running the workflow.

The `report-path` output points to a Markdown file on the runner. The `status`
output is `complete_for_collected_runs` or `incomplete`. A report-generation
error fails the step with `status=error` and an empty path. The example uploads
the report as a short-lived artifact. Review its contents and access before
sharing it. The action reads CI data without checking out PR code.

## Real-world results

| Public source | What validation observed |
| --- | --- |
| [PyTorch workflow](https://github.com/pytorch/pytorch/actions/runs/50650811245) | Seven failed jobs formed one supported test failure group. Attribution was inconclusive. |
| [JAX PR](https://github.com/jax-ml/jax/pull/43797) | A Bazel action count entered the fingerprint for a failed TPU test, so a changing count could split equivalent failures. See [issue #37](https://github.com/Mohit-25-tech/FailMatrix/issues/37). |
| [XGBoost pre-commit workflow](https://github.com/dmlc/xgboost/actions/runs/52066758910) | One failed job log downloaded with insufficient evidence for classification or grouping. |
| [Apache Arrow Python workflow](https://github.com/apache/arrow/actions/runs/52344053763) | One failed job log downloaded and classified as a test failure. It remained ungrouped. |
| [Click workflow](https://github.com/pallets/click/actions/runs/48371594464) | Two failed jobs formed one group in the Markdown report, which flagged incomplete analysis. |

These are observations from specific runs. GitHub retention, permissions, and
reruns can change the evidence available today. See the
[published-wheel audit](docs/POST_RELEASE_AUDIT.md) and
[case studies](docs/CASE_STUDIES.md).

## Report formats

The default terminal format is for triage. Use `--format markdown` for a
shareable report or `--format json` (also `--json`) for structured evidence.
JSON includes sanitized logs, so review it before sharing. These shortened
excerpts are from a [synthetic PR fixture](benchmarks/report_fixture.py) on
`main`. Reproduce the fixture without GitHub credentials with
`uv run --locked pytest tests/test_end_to_end.py`.

**Terminal**

```text
Failed checks observed: 4 job attempts.
Failed workflow attempts: 2 of 2 collected.
Runs whose latest attempt failed: 2 of 2.
Failure grouping: 4 occurrences, 2 unique supported failures, 0 ungrouped.
```

**Markdown** (selected lines)

```markdown
# FailMatrix CI report

Attribution: observed pre-existing failure

Attribution: suspected PR regression
```

**JSON** (selected fields)

```json
{
  "summary": {
    "failed_check_count": 4,
    "failed_attempt_count": 2,
    "unique_failure_count": 2,
    "ungrouped_occurrence_count": 0
  }
}
```

## How to read the results

**Grouping uses exact fingerprints.** A fingerprint combines normalized
diagnostic evidence such as the category, test identifier, error message, and
source location. Complete, supported evidence can group across jobs, platforms,
and workflows for the same PR revision. Generic errors, insufficient logs,
and unverified revisions remain ungrouped. Each group retains its occurrences
and source links.

**Attribution compares evidence at the exact PR base SHA.** FailMatrix looks
for comparable workflow and job execution, including matching workflow files,
runner labels, and steps. The caller and its local reusable workflows must
have matching contents at both revisions. Verification is limited to ten files
per caller chain, including the caller, with a 128 KiB limit per file.
Unverifiable configuration, including external reusable workflows, cannot
support a baseline verdict. FailMatrix reports four possible verdicts:

- **Suspected PR regression:** Each affected execution has a comparable passing
  baseline and the collected evidence contains no conflicting candidate.
- **Observed pre-existing failure:** A comparable baseline reproduced the same
  normalized failure.
- **Possible flaky behavior:** A comparable later PR attempt passed, or one
  baseline run both passed and reproduced the same failure across attempts.
- **Inconclusive:** The available evidence supports no stronger verdict.

A verdict describes the collected evidence. It cannot establish what caused a
failure. Missing logs, skipped steps, and incompatible jobs cannot count as
passing baselines.

### Limits and incomplete evidence

- FailMatrix supports GitHub.com and GitHub Actions. Logs can expire or require
  authentication even in public repositories. Fine-grained tokens need Actions
  and Pull requests read access, plus Contents read access for revision and
  workflow checks.
- PR collection permits up to 300 requests including retries and shares a
  180-second network deadline with baseline reads. Job logs are capped at
  1 MiB each and 10 MiB total, with a separate 4 MiB baseline log budget.
- A known oversized job log can fall back to a single identified failed step, for
  a baseline job too.
  Partial logs can still support a classification, but cannot establish a
  supported group. Unfamiliar tooling may produce an unknown or insufficient
  result. Counts cover only collected evidence.
- Redaction removes recognized secrets and terminal control sequences. Inspect
  every report for sensitive repository details before sharing it.

## Contributing

From a checkout of `main`, run `uv sync --locked` and
`uv run --locked failmatrix --help`. Follow the
[contributor guide](CONTRIBUTING.md) for local checks and the
[fork CI approval policy](docs/CI_APPROVAL.md).

- Beginner: [Align matching-baseline reasons with their verdict](https://github.com/Mohit-25-tech/FailMatrix/issues/58).
- Intermediate: [Preserve pytest IDs with spaces](https://github.com/Mohit-25-tech/FailMatrix/issues/55)
  or [stabilize cross-platform fingerprints](https://github.com/Mohit-25-tech/FailMatrix/issues/56).
- Share usage feedback in the [early user discussion](https://github.com/Mohit-25-tech/FailMatrix/discussions/24).

FailMatrix is licensed under [Apache 2.0](LICENSE). If it helps you triage CI,
consider starring the repository.
