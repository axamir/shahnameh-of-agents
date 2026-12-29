# Shahnameh — Safety & Integrity 1.0
Local proof-of-concept, 29 December 2026. NOT installed or deployed.

## Verified source observations
Repository: axamir/shahnameh-of-agents, observed main 4a75ac050659898523c8c72914a7b89db830cdc0. Source commit f577ffc34d83804b54ae4e245c3ceb09817eab5e changed only CITATION.cff. Four pre-existing malformed workflows: echo-gate-api.yml (line 36 parser failure), echo-gate-scheduled.yml (31), echo-gate-final-fixed.yml (34), agent_keeper.yml (29). The workflows were unchanged by citation work. Three Gate variants and the active manual simple processor accept self-asserted consent, unvalidated record identifiers and write directly with repository permissions. Do not merely correct YAML and reactivate them. No real requests or evidence records were read or executed.

Echo Civilization Engine run 52596617243 completed engine execution but failed the commit step. Heartbeat run 52596617316 succeeded; commit 4a75ac05 changed only heartbeat files. Actual job logs were inaccessible (HTTP 403); a concurrent-writer race is a plausible explanation, not established fact. Citation and tagged edition remain unchanged by these workflows.

## Reference implementation
safety_gate.py is a pure, non-writing local review model with a narrow synthetic contract. It validates bytes/size/shape, strictly typed explicit consent declarations, safe IDs, duplicate keys, out-of-band digest-bound authorization, expiry and review reuse, duplicate versus conflicting IDs, and preserves existing registry state. A claim of consent in JSON is not authenticated consent. A ReviewerDecision is trusted only as a supplied synthetic fixture; a real authenticated approval service is not implemented. REVIEW_READY never means permission to write. No network, file operations, git, messaging, or record-writing capability exists in the gate. The additional human_publication_consent field is a proposal, not an alteration of existing EP-001.

test_git_races.py creates disposable bare Git repositories on the local filesystem, with synthetic data only. It demonstrates disjoint updates can be preserved, overlapping files are held (even if resulting values are identical), scope and push retries are bounded, and no force-push occurs. No production Git credentials or branch are accessed. This is a test-only algorithm, not a ready production retry service; atomic consumption of review IDs, authorization verification and real branch-protection behavior remain open.

Manual test workflow example has read-only permissions, no scheduled or public-issue trigger, no persisted credentials and only synthetic tests. It is not installed. No gate, keeper, heartbeat, or engine workflow was changed, enabled or re-run.

## Run
Python 3.11+ and Git. From this directory:
    python -m unittest -v test_safety_gate.py test_git_races.py

## Outcome
37 review model tests and 8 local Git race tests passed (45 total). Results included. Template parsed successfully, but GitHub Actions has not executed it. No actual request or approval, production deployment, or guarantee of real distributed system safety is claimed.

## Recommended separate next steps
1. Integrate the test-only harness in an isolated repository candidate; keep existing write-capable workflow changes separate.
2. Require an authenticated human authorization bound to the exact issue revision and content digest. Verify append-only storage, atomic uniqueness, consent provenance, and exposure to public requests; no writes or external messages without explicit permission. Only then propose replacing unsafe Gate variants and legacy manual processor.
3. Review the existing keeper behavior and prevent deletion of history or reactivation of automated write flows without a separate approval. For engine and heartbeat, test concurrency, scoped retries and same-file conflicts before any production modification. Preserve version/history semantics and determine desired trigger cadence separately.
