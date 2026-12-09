# Supervised Python verification correction

## Status and scope

This is one source-only correction based on canonical commit
`bfba07aaf56cc1fb9674269c53a0e3298e04db96`. It is not an installation, activation,
budget reset, task retry or release. The failed speech task, original approval,
$0.0287 recorded expenditure and $0.25 grant reservation remain unchanged.

Qualification is **blocked**, not complete: the mandatory unchanged oversize
fixture writes 1,048,592 bytes while the existing verifier hard per-file limit is
1,048,576 bytes. A proposed verification-only 2 MiB bound requires the owner's
separate decision. No exception, skip, replacement assertion or limit increase
is implemented in this revision.

## Reviewed changes

- Make trusted root-owned time-zone data available read-only inside the existing
  network-isolated verifier. Reject writable, foreign-owned or escaping data.
- Reclaim unreachable cyclic test resources after fixture teardown when descriptor
  use reaches 64. Keep the 128-descriptor hard limit; never close live resources
  behind application/test code.
- Preserve hidden real Git administration and provide an empty, read-only Git
  fixture only for pytest. This lets unchanged tests check the source's actual
  `.gitignore`. The fixture has no history, objects, index, hooks or remotes;
  commits, pushes and writes remain denied.
- Count unique collected test identities, including failures from pytest 9
  subtests, rather than inflating completed-test counts beyond collection.
- Run the complete unchanged Python baseline verification for bounded grants
  before reserving a model call. Baseline failure makes zero provider calls.
  All existing model/task deadlines remain enforced; baseline time is not free
  additional execution authority.
- Retain bounded per-check output in private sibling diagnostics, outside the
  generated-code mount, without truncating earlier evidence.
- Supply an offline qualification/replay tool that never submits approvals,
  invokes a provider, changes a production journal or declares a local rehearsal
  qualified. Real qualification requires UID `jarvis-autonomy`, the sealed Python
  inventory and kernel-measured 4 GiB RAM / zero swap / 400% CPU / 512 task limits.

The only changed protected payload files are
`supervised_development_worker.py` and `supervised_development_runtime.py`.
The 49-file activated predecessor remains independently pinned as
`f35fa383a3a031f339cd5046e24baaaa6c3aea109b949c073baf608448df7cee`.
Tests reconstruct it from canonical Git bytes and check the exact changed-file
set. Earlier recovery and migration identities are not redefined. The offline
qualification tool is not added to the installed broker or exposed to requests.

## Evidence and limits

Using the installed sealed Python with disposable original/candidate copies,
network isolation and unchanged verifier limits, the corrected unchanged bridge
suite ran in about 41 seconds: 1,736 passed, 11 existing skips, and the single
oversized-fixture failure above. No tests were removed or suppressed. The
subsequent retained replay independently reproduced the same remaining failure.

The retained candidate fixes the accented suffix example and passes its seven
focused speech tests, Ruff, formatting, Bandit and compile checks. Separate actual
engine comparisons show regressions for learned quoted and hyphen-prefixed
phrases. It remains rejected; no successful proposal or release is asserted.

These measurements used the local developer identity, not the actual production
worker service. They are intentionally recorded as rehearsals. Real source-bound
qualification must be repeated under the actual worker identity and the current
systemd restrictions after the fixture conflict is resolved. It must run every
mandatory stage and independent review; any failure must retain its report and
prevent readiness. One authenticated disposable procedure should capture service
properties and immutable evidence, run without production sockets/credentials or
network access, and verify Guardian remains trusted STOPPED afterwards. It must
not install the correction or repeat activation.

The fixture implementation in the bounded-experience tests now starts from a
passing interface baseline; its deterministic candidate adds the same strict
`answer() == 42` regression as before. An answer of 7 still fails. A separate test
proves that a failing unchanged baseline never reserves or invokes a provider.

## Product follow-up

The requirement for understandable failure reasons, actual cost and live progress
is recorded in `continuous-improvement-dashboard.md`. Technical evidence remains
optional. This change does not redesign or publish the Android app.

## Source regression results before PR review

- Full local repository suite: 3,505 passed, 14 pre-existing opt-in/environment
  skips, 170 subtests passed. One existing Starlette/httpx deprecation warning.
- Final focused verifier, qualification and installer checks: 164 passed,
  one existing opt-in skip. Earlier bounded workflow/Guardian checks also pass.
- Repository Ruff correctness and format gates, high-severity scan of changed
  verification modules and the unchanged product baseline pass.

These source regression results do not supersede the blocked production-identity
qualification above. GitHub CI/CodeQL results must bind to the final PR commit.
