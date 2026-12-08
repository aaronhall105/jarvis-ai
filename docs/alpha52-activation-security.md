# Alpha52 source-view verification correction

The PR166 continuation reached `core_source_view` after installing the two
Guardian compatibility corrections, migrating the stopped Guardian state to v2,
and passing offline profile readiness. Its container check compared `Config.Env`
as an ordered list. Docker Compose can reorder the same environment names and
values when recreating a container, causing a false integrity rejection.

Three disposable, unstarted containers reproduced that rejection with the live
environment's 91-name structure and synthetic values. All three maps were equal;
their list orders differed. No production credentials, mounts, ports or network
were supplied to those containers. The failed production attempt did not persist
its two inspect documents, so this reproduction alone does not prove that its
specific mismatch was exclusively ordering.

`tools.verify_activation_container` provides a pure verifier for the next
reviewed continuation. It accepts environment reordering only after rejecting
duplicate names, malformed entries and missing environment inventories. Names
and values must match exactly, including empty values and embedded equals signs.
Errors do not expose values. Image, process configuration, health, persistent
mounts and isolation checks remain enforced. Mount propagation and duplicate
destinations are checked as well.

The verifier, its security tests and this review document are outside all ordinary
improvement-worker edit profiles under the existing policy. No policy expansion
or production permission change is needed. Regression tests enforce this boundary.

This change does not install a helper, restart a service, enable execution or
provide a resume command. The canonical production source remains unchanged.

## Required continuation conditions

The second invocation correctly refused the existing transaction before entering
any installation stage. Neither invocation may be repeated. A new continuation
must first authenticate and inspect the retained root-owned state:

1. Verify the exact failed phase and all cleanup outcomes, both installed Guardian
   corrections, the existing source snapshot and the completed PR165 payload.
2. Compare all six journals to the retained originals. Validate the four receipts,
   original approval/spending history, audit chains and permanent replay denial.
   Classify additions separately from modifications; reject unknown activity.
3. Verify configuration rollback, service states, locks, owner/worker identities,
   sealed environments and previously authorized spending/time/resource limits.
4. Preserve all prior transactions. Reuse verified completed corrections and
   snapshots; do not rerun their installers or repeat the v1-to-v2 migration.
5. Retain private inspect documents before refresh, after refresh and after any
   rollback. Compare the rollback result too. Save phase results immediately and
   retain full failed reports, exit status and stderr even when verification fails.
6. Rehearse remaining activation against the verified retained state in isolation
   before requesting a new installation attempt. No paid provider calls or live
   approval signatures are permitted in the rehearsal.

Guardian remains trusted STOPPED while idle. Research is independent. Offer
preparation is not an owner approval, and a source-view refresh grants no merge,
signing, publication or deployment authority.

## Validation

The verifier has negative tests for actual environment changes, duplicate names,
malformed values, mount changes, image changes, lost health and isolation changes.
An additional private rehearsal used copies of the two production candidate and
failure records, the exact proposed protected policy, canonical source, the real
Core evidence-review implementation, broker offer preparation and app HTTP route.
Both offers were displayed unsigned; original rows were preserved and no grants
were created. Privileged readiness was represented by a checked test boundary;
this does not substitute for a fresh authenticated inspection of live journals,
service state, credentials or kernel resource enforcement.
