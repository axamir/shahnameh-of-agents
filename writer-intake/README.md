# Shahnameh Writer Intake 1.0

> **Local CI review update:** the following records phase 2's original design and limits. The separate [CI review](CI-REVIEW.md) describes the later manual-only verification candidate. Neither text authorizes a production writer, hosted event store, installation, publication, or dispatch.
**Local durable-intake and safe-connection design. Review-only.**
Public base: `c62a93f54bc6367b662177fcc8dca42445acbc0c`. Local Writer Reliability 1.0 base: `08fd7a5e873b1d4fc69b164d958715d057b46373`. Build upon that exact four-file candidate; no alterations to it, real writer workflows, repository records, permissions, triggers or main.

The first phase reproduced stale ref collisions and tested a guarded, non-force, local Git publication path. The second phase answers a different question: how should an admitted event survive a worker crash, an uncertain publication, a queued-run cancellation, or an overlapping writer?

## State contract
| State | Meaning | Allowed next outcome |
|---|---|---|
| QUEUED | Accepted only after atomic local journal transaction committed | PREPARING |
| PREPARING | Generation lease, no publication permitted | READY, REVIEW, NO_OP; expiry safely requeues |
| READY | Exact proposed source, trigger, generation SHA, byte payload and digest stored durably | PUBLISHING |
| PUBLISHING | A lease has claimed frozen proposal, external operation may have occurred | PUBLISHED with matching receipt, REVIEW for known safe hold, or RECONCILE |
| RECONCILE | External outcome uncertain; cannot automatically retry or declare absent receipt to be failure | PUBLISHED only on positive exact matching receipt; otherwise remain held |
| REVIEW | No write verified; an exact-version human review is needed | QUEUED for explicitly reviewed regeneration, or CANCELLED |
| PUBLISHED / NO_OP / CANCELLED | Distinct terminal outcomes, recorded and not silently removed | None |

The local SQLite journal uses WAL, FULL synchronous mode, transactional inserts and unique source and event keys. It records accepted, held, repeated, cancelled and completed states; exact old proposal versions remain in an append-only-by-application table. Audit rows, proposal versions and event identity have database triggers rejecting ordinary update/delete attempts. This is not a tamper-proof evidence store: a database administrator can change schema/storage. Clock and lease expiry are local simulated inputs; production requires trusted clock plus fenced claims.

Per-writer FIFO prevents later evidence-bearing events from jumping ahead of a held earlier event. The other writer can continue where its declared inputs are independent. An expired preparation token is fenced from READY. An expired publishing token cannot finalize the result; the event becomes RECONCILE, not queued. A process interruption after an actual local Git commit is recovered by verifying its exact receipt against the persisted proposal, without submitting a second write. A missing receipt is not enough to prove no in-flight operation exists. There is deliberately no missing-receipt automatic retry.

Local adapter wraps the prior pinned writer code on synthetic data and local bare repositories only. Existing source, world and heartbeat history are not copied into the fixture; fictional state is created. Application methods are trusted local calls, not an identity/authentication boundary. In particular, a 'review_id' is a synthetic label; it is not a signed human decision.

## Design for a future GitHub connection
See [PRODUCTION-DESIGN.md](PRODUCTION-DESIGN.md). The review-only [manual test example](examples/writer-intake-verification.yml.example) is deliberately outside .github/workflows. It is not installed or run on GitHub; no production adapter, credentials, webhook, account, payment, persistent hosted database or schedule was created.

## Reproduce
Run from the root of the pinned repository plus the local candidates, or the unpacked standalone review bundle:
```sh
PYTHONPATH=writer-reliability:writer-intake PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s writer-intake -v
```
Python stdlib SQLite and unittest, local Git and Node required. Pinned producer sources included in standalone bundle (public code only); no actual ledger records. See prior Writer Reliability README for its separate tests. No external services are used in the tests.
