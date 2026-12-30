# Local Writer Intake 1.0 test evidence
UTC date: 2026-12-30. Pinned public main c62a93f54bc6367b662177fcc8dca42445acbc0c, prior local proposal 08fd7a5e873b1d4fc69b164d958715d057b46373. Runtime Python 3.12.16, Git 2.56.1, Node 24.24.0 on local Linux.

| Suite | Result |
|---|---:|
| Writer Intake (36 journal/adapter cases + 4 inactive workflow text-contract cases) | 40/40 pass, 10.315 s |
| Prior Writer Reliability | 40/40 pass, 19.076 s |
| Prior Safety & Integrity | 48/48 pass, 1.556 s |
| Combined local suite count | 128/128 |

No failures. The earlier hosted 48 Safety & Integrity tests were verified separately and are not a hosted run of these 128 tests.

Highlights:
- Atomic duplicates/conflicts and concurrent admission/claim; transactional persisted event, audit and proposal versions. FIFO for each writer, distinct writer proceeds independently.
- Process exited abruptly after acknowledged admission (entry survives) and separately before database commit (entry not acknowledged and not present). This is process-crash testing, not power-outage or distributed storage durability testing.
- An actual child process terminated immediately after the guarded **local fixture** Git ref update but before journal completion, then reopened and expired its lease. Exact receipt recovery completed the intent with only one local commit; no second push. An unrelated human edit after that commit did not erase the receipt.
- An absent or wrong payload receipt stays RECONCILE. No automatic replay; later same-writer evidence stays queued. Explicit review is exact-version guarded; prior proposal preserved. Missing expected schedule slot is reported as a gap, never manufactured.
- Both actual pinned writers ran against fictional state on the same generation input; both verified local publications persisted. No real history data used.
- Proposed inactive YAML parsed with PyYAML BaseLoader: manual-only workflow_dispatch, contents read, checkout persist-credentials false. It is **not** in .github/workflows and has **not** run on GitHub.

Remaining: actual authenticated durable intake and hosting/retention, source delivery completeness, real GitHub adapter, scoped service identity, distributed lease fencing, exact reviewer authorization, hosted-runtime and integration tests. This is a local design and tested reference model, not a live fix.
