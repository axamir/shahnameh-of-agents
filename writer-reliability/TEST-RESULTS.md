# Writer Reliability 1.0 — local verification record

- Base Git SHA: `c62a93f54bc6367b662177fcc8dca42445acbc0c`
- Date: 2026-12-30 UTC.
- Candidate: 40/40 tests passed (27.207 s). Original Safety & Integrity regression: 48/48 passed (2.919 s). Combined local total 88/88, not 88 hosted CI tests.
- Actual pinned Engine JS and Heartbeat Python entrypoints ran on freshly created fictional fixtures, independently and as a disjoint pair generated on one input revision. The pinned source blob IDs were checked.
- Naive stale push failure reproduced. Both publication orders preserve both writers' disjoint outputs. Stale trigger uses fresh generation input. Disjoint intervening human edits are preserved, overlapping edits including a reverted touch and a changed heartbeat read dependency hold the candidate. Retry bound enforced. A lost response and a timeout after local push are verified from local history with no retry; a timeout before push is held. Receipt replay, mismatched/forged digest, different event IDs, scope, history immutability, generator commit, output symlink and unmarked remote were tested.
- All temporary pushes targeted disposable bare repositories under the fixture root and file protocol only. Actual repository workflow files and data unchanged. The new candidate is not active on GitHub.

Raw local test logs are included in the private review package. Hosted Safety & Integrity run #1 was independently verified earlier; hosted Writer Reliability has **not** been run.
