# Supervised Python verification correction

## Status and scope

This is one source-only correction based on canonical commit
`bfba07aaf56cc1fb9674269c53a0e3298e04db96`. It is not an installation, activation,
budget reset, task retry or release. The failed speech task, original approval,
$0.0287 recorded expenditure and $0.25 grant reservation remain unchanged.

The owner approved preparation and isolated testing of a **2 MiB verification-only
scratch-file allowance**. The mandatory unchanged oversize fixture writes
1,048,592 bytes, exceeding the original 1,048,576-byte scratch cap. This revision
permits that fixture without changing it. Default development sandbox operations,
generated files and generated patches remain limited to 1 MiB. File/patch limits
count UTF-8 bytes and rejected edits are rolled back. No live limit was changed.

Qualification under the actual worker identity is pending one authenticated
**disposable test**, not an installation. Local sealed-environment rehearsals
now pass all mandatory stages on unchanged source. No merge is requested until
the actual identity, production hardening and resource envelope also pass.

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

The changed protected payload files are `supervised_development_worker.py`,
`supervised_development_runtime.py` and `supervised_development_edits.py`.
The 49-file activated predecessor remains independently pinned as
`f35fa383a3a031f339cd5046e24baaaa6c3aea109b949c073baf608448df7cee`.
Tests reconstruct it from canonical Git bytes and check the exact changed-file
set. The actual activation manifest has 52 entries: that 49-file bundle plus
broker policy, private Docker configuration and the separately approved mobile
resource override. The exact override hash is recognized and preserved; altered
or additional configuration is rejected. No resource file is installed or rewritten. Earlier recovery and migration identities are not redefined. The offline
qualification tool is not added to the installed broker or exposed to requests.

## Evidence and limits

Using the installed sealed Python, disposable exact-source copies and the approved
verification scratch allowance, unchanged canonical source passed 1,737 bridge
tests (11 existing skips), Ruff, formatting, Bandit, compilation and independent
source/coverage checks in 44.3 seconds. The retained candidate passed the same
five mandatory command stages (1,738 tests, 11 skips) in 43.9 seconds.

That candidate nevertheless regresses learned quoted and hyphen-prefixed phrases.
The separately controlled actual-engine comparisons reject it. Automated receipt
review establishes source, scope and execution provenance; it is not a semantic
correctness guarantee or release authority. No successful result is handed off.
A disposable negative-control edit that disables correction is rejected by the
unchanged tests, with a real failed-test count, in 43.8 seconds. No original test
was removed, modified or suppressed in any qualification copy.

These measurements used the local developer identity and are explicitly not
production qualification. The consolidated host procedure pins its input archive,
uses the existing sealed interpreter, drops supplementary groups and switches to
the actual installed worker UID/GID before importing changed code. It copies the
live controller's security/resource restrictions, additionally removes network,
credentials and production journal/socket access, and has a 420-second ceiling.
Each Python verification retains its existing 120-second ceiling. Model deadlines,
mobile verification policy, budgets and reservations remain unchanged.

The procedure validates all six journal snapshots and the four reconciliation
receipts before/after using read-only copied databases. It checks original failed
task, approval and spending rows against retained evidence, independently verifies
audit chains, and distinguishes legitimate audit appends from historical edits.
It preserves complete output on failure, without installing, dispatching, signing,
publishing or changing a service. Administrator authentication is necessary solely
to launch the disposable process as the protected worker identity and read the
protected preservation evidence.

The fixture implementation in the bounded-experience tests now starts from a
passing interface baseline; its deterministic candidate adds the same strict
`answer() == 42` regression as before. An answer of 7 still fails. A separate test
proves that a failing unchanged baseline never reserves or invokes a provider.

## Product follow-up

The requirement for understandable failure reasons, actual cost and live progress
is recorded in `continuous-improvement-dashboard.md`. Technical evidence remains
optional. This change does not redesign or publish the Android app.

## Source regression results before PR review

- Full local repository suite: 3,512 passed, 14 pre-existing opt-in/environment
  skips, 170 subtests passed. One existing Starlette/httpx deprecation warning.
- Final focused verifier, qualification and installer checks: 164 passed,
  one existing opt-in skip. Earlier bounded workflow/Guardian checks also pass. Additional procedure,
  archive, preservation and activated-manifest tests pass, including negative
  cases for changed records, spending, scope and configuration.
- Repository Ruff correctness and format gates, high-severity scan of changed
  verification modules and the unchanged product baseline pass.

These source regression results do not supersede the pending production-identity
qualification above. GitHub CI/CodeQL results must bind to the final PR commit.
