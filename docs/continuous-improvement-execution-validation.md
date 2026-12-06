# Continuous improvement execution validation

Source-only implementation on `feat/continuous-improvement-execution`, combining
PR157 discovery, PR158 dashboard and PR159 bounded contracts. No production
process, permission, key, backend or installed application was changed.

## Regression checks

The final pull request records exact-source results for the complete Python,
Android, product baseline, typing, formatting, security and GitHub CI/CodeQL gates.
Local regression runs passed 3,262 Python tests (14 skips and 170 subtests) and
426 Android tests (395 phone, one Watch and 30 protocol). Both lints match
Alpha51 exactly: 194 phone warnings and 22 Watch warnings, with no additions.
Local application builds are unsigned. Small-screen and 200% text previews cover
Researching, Available improvements, In progress and Results. All required
checks remain enabled. The initial Robolectric download failure was resolved by
using Maven Central's canonical endpoint without changing dependency versions.

## Actual mobile qualification

The complete initial offline sandbox measurement ran all 424 phone/Watch/protocol
tests, both lints, unsigned builds and the product baseline in 129.4 seconds.
The five-minute verification-only allowance is separately signed and policy-gated;
provider calls still expire at 120 seconds, with unchanged call/token/cost limits.
The absolute task lease is bounded by their sum (at most seven minutes) and
also ends no later than the original owner approval expiry.

The verifier no longer copies immutable dependency JARs into writable tmpfs.
A 2 GiB resource experiment failed under memory pressure; the tested envelope is
4 GiB RAM, no swap, four CPUs and 512 tasks. Kernel resource limits, sealed tools,
source identity, complete successful checks and independent review must match
before mobile readiness is granted. No production resource limits were changed.

The opt-in real qualification suite exercises both presentation profiles through
actual source edits, builds, tests, independent review, protected result export,
and a separately signed mocked draft-PR publication. It checks duplicate approval
handling and verifies the original implementation signature cannot authorize
publication. Final timings, source SHA, environment digest and report hashes are
recorded in PR160; the evidence is retained in the isolated qualification bundle.

## Authority and test limits

Provider responses are deterministic fixtures using disposable test keys. No
paid request, live owner signature, live broker task, production publication,
physical-device interaction or installation is claimed. Existing multi-item queue,
research independence, failure, retry, revocation, STOP and restart tests remain.

The proposed resource override is an uninstalled example. Broker and Guardian
mobile policy settings default off. Source review/merge and an exact protected
rollout still require separate owner approval. Signing, OTA publication,
installation and backend deployment retain their existing approval boundaries.
