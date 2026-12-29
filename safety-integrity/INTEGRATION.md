# Safety & Integrity 1.0 — integration review
Prepared locally from public main 4a75ac050659898523c8c72914a7b89db830cdc0. No push, live workflow invocation, issue access, or actual record processing.

## Candidate operational changes if separately approved and published
- Four old Echo Gate workflows and the malformed legacy agent_keeper become manual-only, zero-permission safety-hold notices. This intentionally stops the existing manual simple Gate from writing. The scheduled Gate and old keeper had malformed YAML; the candidate does not restore their write/schedule behavior. The actual daily k_keeper, Echo Engine, Core Loop, and Living Heart are unchanged.
- The legacy public issue processor exits nonzero and never reads issue bodies or writes records. No direct executable legacy intake remains in these four Gate workflow paths.
- One new manual-only workflow runs synthetic tests with contents: read and checkout credentials not persisted. It has no push, schedule or issue trigger.
- The test-only model and disposable Git race tests do not change the real engine. The integration adds a containment check for the legacy entrypoint and workflow contract.

Original versions are preserved in Git at the pinned base, e.g. https://github.com/axamir/shahnameh-of-agents/tree/4a75ac050659898523c8c72914a7b89db830cdc0/.github/workflows . This candidate does not repair all possible repository security problems, verify historical consent, implement authenticated reviewer identity, or authorize automatic publication. An authenticated, digest-bound human decision and an atomic append-only implementation are prerequisites to any later write-capable admission. Existing invitations and other workflows are outside the approved scope.

All work here is a proposal. Review and explicitly approve the exact commit before any publication. If the user wants to restore legacy admission, do not restore old write-capable code without new design approval.
