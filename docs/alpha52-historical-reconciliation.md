# Alpha52 historical operator reconciliation

This change prepares local protected recovery. It does not install the extension,
change a production record, enable execution, refill a budget, or approve a task.
Normal research and rotating code reviews continue independently.

## Exact reviewed history

The owner-authenticated read-only inspection on 2026-12-06 found four operator
requests at source `3022a3be65af7c508410a08e580cb39d234a09f9`:

| Request | Original operation | Evidence |
| --- | --- | --- |
| `5a7f8491-e6dd-4a73-a873-0f77a0583bc9` | prepare_development | No linked task, admission or execution |
| `a5c5a1c9-f6c4-45d6-8cdd-e74e8c68a8e1` | prepare_development | No linked task, admission or execution |
| `7e636b13-dc6b-4eff-ba8b-8be2a8bd9266` | prepare_development | No linked task, admission or execution |
| `7b91151d-bee4-478b-bef6-2f660057596c` | activate_development | Task `7e0cf962-fb25-4ce2-8351-01d015173d7e` FAILED, never started, zero provider calls; approval remained unadmitted with no receipt |

Each original call says **uncertain**, has a null result, and has matching
accepted/uncertain audit entries. All four authorizations expired on November 13
and belong to a revoked Guardian generation. The original exception text was
not persisted. The failed activation might have attempted Guardian control;
absence of a result is not evidence that no control attempt occurred.

Separate historical calls cost $0.0159075 and $0.0209195 ($0.036827 total).
The first has an existing accounted-abandonment record; the second is awaiting
review. Both original reservations of $0.882 remain recorded. Neither is part of
this recovery, refunded, retried or approved. The findings establish no admitted
implementation or recorded provider spending for the four target requests; they
are not an independent provider billing audit.

## Protected implementation

`supervised_development_reconciliation.py` pins the four request IDs and original
signed-body SHA-256 values from the inspection. It rejects any other unresolved
request. A fresh evaluation checks:

- Current trusted STOPPED state, expiration and revoked generation.
- Exact signed body, P-256 owner signature using the enrolled public key, request
  fingerprint, operation, actor, source identity and original uncertain outcome.
- Both original audit hash chains and the target requests' outcome/timing entries.
- Preparation requests have no task, admission or later activation reference.
- The activation's task, parameters, approval, admission fingerprint and admission
  audit agree. The task never started, is FAILED, has zero calls and no spending;
  the approval is still unadmitted with no execution receipt.
- All historical tasks are terminal; call counts and finite accounted spending
  agree. Unknown costs, over-reservation costs, running work, orphan spending and
  unrelated uncertain worker/admission effects block continuation.

### Admission actor compatibility correction

The first installation completed, but reconciliation stopped before creating its
receipt table. The retained transaction is `blocked_reconciling`. The subsequent
owner-authenticated read-only inspection confirmed zero committed receipts,
unchanged original tables, correct administrator identity propagation, available
protected locks, inactive broker services and trusted Guardian STOPPED state.

The rejected condition incorrectly compared the admission audit's `actor_uid`
with the owner's UID 1000. The original admission event instead contains UID 0:
the fixed root broker relay is the admission socket's authenticated peer. The
separate operator audit records UID 1000. Historical source
`3022a3be65af7c508410a08e580cb39d234a09f9` and current runtime both configure
`DevelopmentAdmissionBroker(relay_uid=0)`; its writer records that peer UID.
This is a reader/writer identity mismatch, not missing admission evidence or a
change to the original records.

The correction requires exactly integer UID 0 for the admission event and retains
the owner UID/signature checks on the operator side. It still requires one event,
the correct approval, task, operation, category and source, and now explicitly
requires the accepted event's null result hash. Both complete audit chains remain
mandatory. There is no fallback accepting arbitrary actors or incomplete evidence.

The non-secret captured admission entry is a regression fixture; the test
reproduces its exact canonical bytes and hash using the existing audit writer.
The complete isolated recovery fixture now uses the real admission broker with
disposable test signatures rather than inventing an owner-UID admission event.
Negative tests include wrong actors (including owner and worker UIDs), booleans,
wrong identities, duplicate events, non-null results and broken audit chains.
The inspection exports redact signatures, so they are not claimed as an offline
reproduction of the complete live signature proof. Fresh protected validation
remains mandatory after a separately approved correction installation.

The local owner-only `development-reconcile-history` command adds a new
`development_reconciliations` table to the existing protected operator database.
It appends four evidence receipts in one FULL-synchronous SQLite transaction.
Every original table is hashed before and after the append; changed originals
abort and roll back. Receipts record the historical observation and a separately
recomputed proof. They say `successful: false`, `original_status: uncertain`, and
`replay_permitted: false`. No old row or audit entry is updated or removed.

An interrupted transaction either commits all four receipts or none. A complete
retry only verifies existing receipts; partial or conflicting evidence blocks.
Original broker replay checks remain unchanged and reject these request IDs
permanently, including after receipt creation and restart. No worker/API/socket
route exposes reconciliation. Imports do not perform recovery.

The writer requires normal local owner administrator authentication, trusted
installed hashes, Guardian's lock, inactive legacy/controller/timer and broker
sockets/services, no worker processes, and exclusive existing broker locks. It
neither stops nor starts services. The controller database remains read-only.
The read-only `development-history-check` can inspect active broker services under
consistent database snapshots; controller/timer inactivity and worker quiescence
remain required. It independently rechecks original evidence and rejects missing,
changed or incomplete receipts. A receipt checksum alone never establishes truth.

## Separate installation and activation approvals

1. Review and merge the exact PR commit only after all GitHub checks pass and
   owner approval. No automatic merge is configured.
2. Prepare immutable staging and requalify source-bound worker/mobile readiness
   against the actual merged source. Preserve the existing sealed environments,
   credentials, operator keys, data, journals and application installation.
3. Obtain approval of the exact protected installation and recovery operation.
   Use the existing installer upgrade transaction. The frozen Alpha52 predecessor
   is `59b5f3a6e07387a3335e4ae967f3c078dbb7330a48f8ddf7900e2b5c86347f88`,
   with 48 source files. The first recovery installation has frozen bundle
   `5045002d7da2d570040fef34acd38ce5df839d797d60b09f0cbb2c28754ba027`
   with 49 source files. Its corrected successor is
   `a5f40a67940811e2d624205a22665fb7683ff5dd2ec8087cf735d92df9c91484`;
   only the reconciliation module differs within that payload. The installer
   verifies the frozen predecessor bytes and inventory independently of its
   destination. Policy, permission and spending limits are not changed.
4. Preserve service states and consistent ledger backups. Keep research/Core/
   gateway running. Stop only the protected controller/timer and broker roles as
   required by the reviewed installation/maintenance sequence. Keep Guardian
   trusted STOPPED; never RESUME it for maintenance. After upgrade verification,
   invoke installed `development-reconcile-history` once. On failure inspect the
   durable state; never delete a transaction or replay an original request.
5. Run installed `development-history-check` and verify every original row,
   original audit chain, approval, spending total, policy, key and Guardian state.
   Restore only previously active broker sockets/services; leave implementation
   controller/timer inactive until the separate activation continuation.
6. The existing home-directory Alpha52 activation helper remains **unchanged and
   blocked**. A reviewed continuation must bind the new installed bundle and
   manifests, and use the installed read-only history check in place of only its
   categorical historical-uncertain-row rejection. Preserve every other check,
   including pending tasks, unknown cost, existing grant exclusion, exact source,
   environment qualification and resource verification. Do not add an ignore
   flag or an ID-only exception. Do not run the old helper after this upgrade.
7. Continue only within the previously approved $1 total / $0.25 per improvement,
   one model call, no-refill policy, unchanged 120-second model deadline, and
   separately bounded 300-second mobile verification with 4 GiB RAM, no swap,
   400% CPU and 512 tasks. No genuine improvement is approved during maintenance.

A code-only rollback retains reconciliation receipts and original journals;
never restore old DB snapshots over newer history. The old activation helper
will continue refusing uncertain records, which is a safe rollback outcome.
No Android/Watch code or OTA artifact changes are needed for this recovery.
Final live reconciliation and source-bound activation qualification remain
pending exact-source installation approval; tests are not represented as live
recovery or owner approval.

Do not rerun the original installer, recovery launcher or activation helper after
the blocked attempt. Preserve the original transaction and backups. A later
approved maintenance sequence must start from the installed 49-file predecessor,
independently check its current state, satisfy the existing installer service
preconditions, and retain all original transaction evidence. No service-state,
lock, spending or journal requirement is relaxed by this source correction.
