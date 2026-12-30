# Writer Reliability & Intake — manual-only CI candidate
Status: **local, pre-publication review**. Not a production connection. Public base `c62a93f54bc6367b662177fcc8dca42445acbc0c`; prior local phases `08fd7a5e873b1d4fc69b164d958715d057b46373` and `d2ec6920e36bb7a26ec98cac6e55f8a56b7f9185`.

## Exact proposed public scope
The candidate adds the two previously tested local prototypes, their documentation, and one manual-only workflow: `.github/workflows/writer-intake-verification.yml`. The review example is byte-identical to that file and the integration test requires a match. The new workflow does not change any existing workflow, trigger, permission, source producer, data record, site, translation, legacy safety hold or historical Git object. It does not host or enable the Writer Intake backend. All test outputs are synthetic; no raw historical data, external webhook or secret is sent by the new workflow.

The new job:
- only `workflow_dispatch`; requires repository `axamir/shahnameh-of-agents`, `refs/heads/main` and that event type. No schedule or push trigger.
- standard GitHub-hosted `ubuntu-latest`, timeout 10 minutes, permissions `contents: read`, checkout with `persist-credentials: false`.
- official actions pinned to observed Git commit IDs: checkout v4 `11d5960a326750d5838078e36cf38b85af677262`; setup-node v4 `49933ea5288caeca8642d1e84afbd3f7d6820020`; setup-python v5 `a26af69be951a213d495a4c3e4e4022e16d87065`. No arbitrary third-party action, secret injection, artifact upload or workflow write step.
- Node 20 and Python 3.11; independently executes 40 Writer Reliability, 40 Writer Intake and 48 Safety & Integrity tests. Both new suites use exclusively disposable local bare fixture repositories and fictional state. Only the original pinned public producer code is exercised. No production connectivity or scheduler semantics are tested.

Local QA uses available Node 24.24.0, Python 3.12.16 and Git 2.56.1: local success is not hosted runtime verification. All 13 workflow YAML files parsed; the new job's permission, trigger, ref guard, pinned action references and smoke command lines were checked. Full GitHub workflow syntax/runner acceptance requires the separately approved real dispatch.

## Publication and rollback guard
One single, reviewed, fast-forward commit on main; no history rewrite, merge of unrelated files or permission change. The intended commit message ends with `[skip ci]` to prevent existing push-triggered Engine/Heartbeat workflows being launched by this particular publication; see [GitHub's documented skip behavior](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs). It only affects this commit's push/pull_request-triggered runs. Independent scheduled workflows may still run, and branch-required checks may stay pending; if an applicable protection blocks the update, stop rather than override. Confirm effective behavior by reading public workflow run status after any approved publication. Do not disable existing workflows to make the publication pass.

If main advances with only reviewed existing generated state/log files, do not overwrite them; build and compare a new equivalent tree preserving the latest unrelated paths, subject to explicit approval of the updated target or pre-agreed exact conditional scope. Stop if any protected or candidate path changes. Recovery approach: an explicitly approved corrective/revert commit preserving history; never force push. This is not authorization to publish, dispatch, or alter live writers.

Repository is public; GitHub states standard hosted runners in public repositories are free ([billing docs](https://docs.github.com/en/billing/concepts/product-billing/github-actions)). No larger runner, cache or artifact upload requested. Existing account limits or site-side errors may still prevent a run. No paid service is part of this review.

## Subsequent actions
1. Review the exact candidate tree and explicitly approve public push.
2. Verify exact remote tree/paths and verify no push workflow started because of this commit (separate scheduled runs may occur).
3. Explicitly approve one manual run of the new read-only workflow on main if its payload still matches; verify run ID, SHA and test counts from job logs.
4. Stop engineering expansion after this evidence checkpoint and prepare C&C submission; the actual durable service and writer cutover remain independent, unapproved work. Do not claim GitHub-native event delivery is complete or exactly-once in production.

Local integrated verification result (2026-12-30 UTC): **128/128 passed** (40 reliability, 40 intake including contract checks, 48 safety). Timings 19.056 s, 10.642 s and 1.071 s respectively. Results from local Linux runtime only; no GitHub dispatch in this stage.
