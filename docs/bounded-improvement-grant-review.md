# Bounded improvement grant: protected boundary review

This is executable protocol and journal code with adversarial tests, **not an
enabled execution path**. No production dispatcher, Guardian, installer, worker,
Android signing code or existing admission signature accepts this protocol yet.
No live grant was created. The current installation and its keys are unchanged.

## Implemented in this source change

`tools/supervised_development_grants.py` verifies a new domain-separated P-256
owner signature and atomically records a bounded authorization in the existing
protected broker Ledger. The grant binds the improvement/revision, exact prepared
offer digest, task identity, immutable source, paths, verification profile,
provider/model, calls/tokens/cost/time ceilings, policy digest, expiry, revocation
epoch and destination. The exact prepared offer must match after trusted readiness
checks; a client or worker cannot supply the readiness adapter.

The signed operations are preparation, coding, tests, independent verification
and preparation of a protected local result. Merge, production signing, publication,
deployment, installation, general Guardian resume and arbitrary commands are absent
and rejected. Draft-PR delegation is also deliberately absent until its existing
separate integration identity can validate a result-bound derived receipt.

The journal retains multiple grants, supports pagination, reserves integer costs
transactionally, rejects duplicate task/revision approvals under fresh nonces, and
returns an existing receipt on an exact retry. Revoked/expired approvals display
their actual status. No timeout releases uncertain spend or replays an external
effect. The initial total reservation ceiling is at most $1, never an increase in
the protected trial budget. This source has no spend/replenishment/execution method.

Legacy admission/preparation/activation signatures retain their existing meaning.
The new verifier rejects those domains and the existing broker rejects new grants.
No epoch is inferred from a legacy generation. A legacy Guardian therefore fails
closed, rather than making all existing grants executable.

`tools/supervised_development_profiles.py` adds explicit new-protocol profiles for
two phone presentation helpers, phone colors/styles, and Watch colors/styles/strings.
Legacy `editable_path` remains unchanged. There is no blanket Java/XML allowance.
Manifests, build logic, baseline pins, approval/update/key code, storage, Watch
transport and protected screen sources are excluded. Mobile profiles require
phone/Watch/protocol tests, both lints, unsigned builds, the product baseline and
independent review. Merely passing the schema cannot claim a verifier is available.

## Concrete owner decision before changing execution authority

Approve implementing the protected adapters that allow **one real owner-signed
grant to authorize one bounded task**, including task-specific Guardian activation
and automatic preparation/testing/independent verification. Routine task completion
would preserve unrelated queued grants; emergency STOP would revoke all outstanding
execution rights. All existing production release gates remain separate.

This decision is required by the owner's instruction to keep execution-authority
changes subject to owner approval. It does not approve deployment, a live task,
spending, merge, production signing, publication or installation. The concrete
contract above is the proposed boundary; any material enlargement requires a new
decision. The current draft is not safe to present as a working one-button journey.

## Remaining work after that decision

1. Add a reviewed Guardian epoch/task-lease migration with quiescence checks and
   independent STOP fencing. Wire protected broker/controller admission to the
   original grant; never fabricate legacy owner signatures.
2. Connect discovery evidence to the existing Core candidate/scope review and
   trusted readiness projection. Only feasible, costed offers may show Approve.
3. Provision and verify an offline mobile verifier under a separately authorized
   installation. Do not borrow the owner's mutable SDK, signing keys or credentials.
   The installed sealed environment currently supports Python only.
4. Connect Android Keystore signing, durable progress and exact result admission;
   retain uncertain-effect reconciliation and independent verification.
5. Implement the separately scoped draft-PR handoff through the existing integration
   identity. Keep merge/sign/release/deploy/install protected.
6. Complete end-to-end sandbox scenarios, protected migration rehearsal, CI/CodeQL,
   security review and owner-approved rollout. No end-to-end execution claim is made
   by the protocol tests in this PR.

Local read-only inspection on 2026-12-05 found Guardian state format 1, STOPPED,
with no revocation epoch, and the existing sealed Python worker environment.
Those observations are not a complete live integrity attestation.
