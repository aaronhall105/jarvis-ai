# Alpha52 Guardian activation compatibility

The owner-approved activation at canonical `fa2222d8ccbd8ab62bd649198f5bf7d2c6b7f783`
passed all 56 consolidated preflight checks and stopped at `restore_protected`.
No Core refresh, candidate review, offer preparation or controller schedule
activation was reached. Original transaction files and diagnostic logs must be
retained. Do not rerun the activation script or broker upgrade.

## Two independent compatibility failures

The broker's Guardian module supports version-2 task leases, but the independent
Guardian unit and its `ExecStopPost` still invoke the October bootstrap module at
`/usr/local/libexec/jarvis-autonomy/guardian.py`. Its pinned SHA-256 is
`87c44c8ccc085be835ce0a429958ce1543d9f4bfa29db6a7cb3af9a8bed50e0e`.
The canonical module SHA-256 is
`e329610146cabb4721b86bf9c99d582e13d0b3b6c65e69aa817536a878d3d03a`.
The old `watch()` begins with `stop(0)`, which writes a version-1 state even after
the broker module has explicitly migrated the stopped state to version 2.
Both modules can therefore report trusted STOPPED while disagreeing about task
lease support. File integrity alone did not detect this component mismatch.
The exact installed predecessor reproduces this downgrade on disposable state.

Separately, the existing read-only status adapter accepts exactly three fields
from `Guardian.status()`. Valid task-lease status includes `revocation_epoch`,
and an active task also includes `task_lease` and possibly `previous_generation`.
The adapter consequently reports UNKNOWN even when Guardian itself validates
its policy, installation and state. This PR accepts only those known fields,
validates their types and relationships, compares the complete two observations,
and returns the same three-field wire response. Unknown fields, malformed or
expired leases, an unauthorized reader, integrity failures and concurrent
revocation remain rejected. No operation or approval endpoint is added.

## Actual retained installation

Unprivileged post-failure inspection verified all 57 Guardian manifest entries,
the PR165 broker payload and both exact after-upgrade manifests. The approved
policy/resource/mobile-manifest changes were rolled back to their previous
bytes. The root-owned merged-source snapshot remains installed. The independent
Guardian is trusted STOPPED; the implementation controller/timer are inactive.
Core remains healthy on its previous image and read-only source view. The
research gateway remains active.

The protected root transaction state, its safety-cleanup details and the
post-attempt six journal copies require normal administrator authentication.
They must be inspected before any continuation. Earlier successful evidence is
not substituted for a fresh post-attempt check of the four receipts, original
rows, audit chains, approvals, reservations and spending. The retained Guardian
migration/restart audit entries must be preserved as history, not removed.

## Continuation requirements

1. Review and approve the exact compatibility correction before production
   installation. Preserve the completed broker upgrade and source snapshot;
   neither is a replayable step. Inspect the retained transaction and verify
   every known rollback byte, recovery receipt and original record first.
2. Independently verify the standalone Guardian, broker Guardian, public status
   adapter, service commands, manifests, owner/worker identities, locks and idle
   state. Upgrade the standalone Guardian to the already-reviewed canonical
   implementation, and install the reviewed status correction together. Stop the
   old unit before replacing its module so `ExecStopPost` cannot downgrade a new
   state. Update only the exact reviewed file hashes in the existing protected
   manifests; retain all other pins and all historical bundle evidence.
3. Reapply only the configuration that the failed transaction rolled back.
   Re-establish task leases using the explicit protected migration only if live
   state is version 1, no grants exist, and the worker is quiescent. Never rewrite
   the state directly. A version-2 state must be validated and retained instead.
   Verify that actual service restart and STOP preserve version 2 and revoke
   old epochs, and that the authenticated public status response is trusted.
4. Validate the exact approved source, sealed Python/mobile tools, source-bound
   qualification, resource properties, effective provider token caps and pricing
   without provider calls. Source changes require their own reviewed commit and
   source-bound qualification; do not relabel existing qualification evidence.
5. Continue only uncompleted Core source-view refresh, evidence-backed candidate
   preparation and offer preparation. Verify unchanged backend image, settings,
   persistent mounts and health. Validate at least two ready bounded offers via
   the existing authenticated app endpoint, and the independent research backlog.
6. Recheck preserved journals/receipts and zero new grants/provider calls before
   enabling the controller timer. Guardian stays trusted STOPPED while idle.
   No approval, merge, signing, publication or generated deployment is automatic.

Limits remain $1 total, $0.25 per improvement, one call, no refill, 120 seconds
for the model, 300 seconds for mobile verification, 420 seconds combined, 4 GiB
RAM, zero swap, 400% CPU and 512 tasks. No Android/Watch application change is
needed for the status wire-format correction. Phone screen/tap verification
remains a physical-device check, never a simulated owner signature.
