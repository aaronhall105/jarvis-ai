# Bounded improvement implementation and boundary review

The owner approved source development of PR159's protected adapters. This branch
implements those adapters and the Android journey. It does not enable them on the
machine, create a live grant, change production permissions, spend money, merge,
deploy, sign, publish or install an application. The existing installation and
keys are unchanged.

## One bounded implementation decision

The original `jarvis-bounded-improvement-grant-v1` P-256 domain and signed fields
remain valid for their original limits. Mobile grants use a separate v2 domain
and an explicit signed `verification_seconds` field, capped at 300 seconds.
The model-call window remains at most 120 seconds; call, token and spending
limits are unchanged. Both broker policy and Guardian policy must separately
provision the mobile allowance; no existing approval acquires extra time. One real enrolled-owner signature binds the improvement revision,
exact displayed offer, task UUID, source SHA, paths, verification profile, model,
call/token/cost/time limits, policy hash, revocation epoch, expiry and destination.
It authorizes preparation, coding, tests, independent verification and preparation
of a local result. The broker rechecks the original signature at admission; it
never manufactures a legacy preparation, activation or approval signature.

Android displays the benefit, acceptance criteria, file count and maximum cost.
Technical scope remains available in details. Approve starts system phone-owner
authentication, then uses the existing enrolled Keystore key. A missing key fails
closed instead of generating a replacement. Per-improvement durable submission
identities prevent a duplicate tap, lost response or restart from silently issuing
another grant. Researching, Available improvements, In progress and Results remain
separate, scrollable sections. Stop has a separate client queue and reads a fresh
Guardian generation before signing the existing STOP command.

The prepared result remains subject to the existing separate result review and
publication controls. The grant does not delegate PR publication, merge, production
signing, deployment, OTA publication, installation or general-purpose RESUME.

## Existing systems are connected

- The existing Governor discovery tables, six-hour rotating code reviews, blob
  cache and persistent multi-finding backlog remain the research system.
- The protected coordinator reads existing reviewed Core candidates and research
  findings. Only a narrowly supported structural finding can become an automatic
  offer: the exact bare exception handler is reproduced from the committed blob,
  the source is clean, paths pass the existing Python profile, and the objective
  and proposed new regression-test path are fixed by the trusted adapter. Source
  prose is never copied into instructions. Unsupported findings remain hypotheses.
- Explicitly reviewed Core presentation scopes can select the narrow phone/Watch
  profiles; the legacy candidate queue and `editable_path` are unchanged.
- Readiness uses the actual protected worker configuration, source snapshot,
  token/cost bounds and sealed verification tools. GET/status cannot prepare a
  task, reserve money, sign an approval or call a model.
- Offers, preparation cooldowns and grants live in the existing root broker
  journal. At most four expensive preparation attempts occur per controller
  slice. A failed attempt has its own six-hour cooldown so later items continue.
- Genuine approval wakes the existing controller service. A new five-minute
  retry timer targets that same service and is packaged **disabled**. Research
  remains on its independent observer schedule; there is no second coding engine.

## Guardian, STOP, spending and recovery

Guardian v2 carries a revocation epoch and at most one task lease. Migration
requires explicit protected policy, trusted STOPPED state, root identity and
confirmed process quiescence. No automatic migration or live policy edit occurs.
Normal completion terminates/reaps the worker and preserves the epoch for unrelated
queued grants. STOP, legacy RESUME and uncertain shutdown rotate the epoch. A
bounded lease cannot activate generic broker work or a legacy development task.

The existing operator socket owns journal writes. Coordinator mutations require
kernel-verified root identity; relay and worker peers cannot claim, activate,
complete or recover tasks. Worker admission remains on its existing separate
socket, checks its fixed UID, reads the protected original grant and checks the
exact current task lease. Slow readiness/source checks run outside the STOP-serving
operator broker. The worker watchdog and per-call/result checks enforce expiry,
STOP and revocation through the entire workflow.

Reservations remain integer micro-dollars with PR159's total ceiling of $1.
There is no silent budget reset. A task blocked while still queued has provably
made no call: its unused reservation is released and it may retry readiness after
five minutes under the same unexpired signature, re-reserving within the budget.
Once a task was claimed, uncertain spend stays reserved. Interrupted work is
marked for reconciliation and never automatically replayed. Failed or reconciled
items do not occupy the execution slot after quiescence is proven.

Independent review uses the existing protected review runner outside candidate
code, checks the actual diff and verifier receipts, and requires successful
profile checks. Candidate code cannot edit broker/Guardian code, credentials,
signing material, verification policy, manifests, build logic or baseline pins.

## Restricted mobile verification and qualification

The exact PR159 paths remain unchanged: two phone presentation helpers, phone
colors/styles, and Watch colors/styles/strings. There is no blanket Java/XML
permission. Watch transport, voice, storage, approval/update code and protected
screens remain excluded.

`SealedMobileVerifier` uses a separately root-owned, read-only, hash-inventoried
JDK/Gradle/SDK/dependency/assets bundle. It rejects private key/configuration files,
unsealed objects, external links and drift. Candidate source is mounted read-only
inside the existing network/PID/user namespace sandbox. Gradle has ephemeral
writable build directories and cache copies, no host home, no `/proc` inspection,
no credentials and no dependency downloads. Build signing is explicitly disabled;
APK structure and absence of signing blocks/certificates are checked. Mandatory
phone/Watch/protocol tests, both lints, unsigned builds and the unchanged product
baseline must all pass. Independent review checks all three test result counts
and the common sealed environment digest.

Readiness requires a root-protected qualification bound to the exact base source,
all mandatory checks, both mobile profiles and independent review. The tool
inventory digest is stable across qualification; root-owned metadata and exact
file hashes still protect every tool. A qualification run must leave 30 seconds
of headroom within the separately signed verification allowance.

The original complete isolated run took 129.4 seconds, demonstrating that the old
shared 120-second window was insufficient. The new mobile-only allowance is five
minutes, with a maximum seven-minute total task lease, additionally capped by
the original owner approval expiry. Provider admission still
expires after the original 120 seconds; verification cannot reserve a later paid
call. Failed checks are still failures, and no check is skipped to fit the limit.

Immutable dependency artifacts are read from the sealed mount rather than copied
into writable tmpfs. Qualification uses a fixed cgroup envelope: 4 GiB RAM, no
swap, four CPUs and 512 tasks. A 2 GiB experiment failed under memory pressure;
that failure was retained, not converted into a pass. Production readiness reads
kernel cgroup limits and refuses an unqualified envelope before any paid call.
The proposed systemd override is an uninstalled `.example` file, not an automatic
permission or resource-budget change.

The opt-in `test_mobile_qualification.py` uses disposable genuine signatures and
fixed provider responses to run actual phone and Watch edits, every required
check, independent review, result export and a mocked separately signed draft-PR
handoff. It cannot call a paid provider or publish a real PR. Exact final-source
results and qualification hashes are recorded in PR160. The source-bound tool
manifest remains in the isolated test bundle until an owner-approved installation.

Result export now validates the original bounded parameters and passes the exact
profile into the existing independent reviewer. Android accepts only the reviewed
mobile presentation paths for the separate publication request. The original
publication signing domain is unchanged; an implementation signature is rejected
as publication authority. The publisher still creates draft PRs only, with
separate owner merge/signing/deployment controls.

## Protected payload and historical baselines

The Alpha51 40-file source bundle is independently reconstructed from
`ab84c54f0eb1eebe20250c340124254bfa7515c2` and retains its exact identity:
`84b2bd7c00e5d1211eec9a00db5963adca0cb2c220e59ea260c0ec5567c71de2`.
All older source bundle pins and inventories remain frozen.

The separately reviewed 48-file destination adds six protected improvement modules,
the unchanged product verifier, and the disabled controller timer. Its pin is
`59b5f3a6e07387a3335e4ae967f3c078dbb7330a48f8ddf7900e2b5c86347f88`.
The changes to existing payload modules are limited to Guardian leases, journal
admission, bounded controller/pipeline execution, restricted scope/readiness and
profile verification. Installer tests reconstruct historical bytes, test exact
inventories, preserve policy/database/private configuration and exercise rollback.
The product baseline manifest, protected screen hashes, signing identities,
release workflows and sealed Python dependency lock are unchanged.

Installing this source does not set `bounded_improvements`, grant Guardian
`bounded_tasks`, migrate the state or enable the timer. Those are separately
reviewed production authority changes and have not been performed.

## Verification and remaining gates

Disposable-key tests exercise original-signature admission, multiple queued items,
duplicate approvals, tampered terms, independent real Python edits/tests/review,
failed tests followed by successful unrelated work, readiness retries without new
consent, interrupted work, key/epoch revocation, emergency STOP and mobile refusal
before spending. HTTP tests use a disposable broker journal and reopen it on the
transport thread rather than sharing SQLite handles across threads. Android tests
cover cross-language canonicalization, altered visible terms, restricted paths,
limits, expiry, duplicate/restart behavior, owner-authentication refusal, large
text, navigation and previews.

Remaining owner-controlled actions are source review/merge and a concrete,
separately reviewed installation/authority rollout, including the explicit mobile
verification budget and tested resource envelope. Live provider spending, physical-device testing,
production signing, backend deployment and OTA publication are not part of this
source-development authorization.
