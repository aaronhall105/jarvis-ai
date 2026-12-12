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

Qualification under the actual production worker identity is **blocked by an
execution-boundary conflict**, not awaiting another administrator command. A
STOPPED Guardian kills that host UID even in a disposable transient service.
Local sealed-environment rehearsals pass the mandatory command stages on unchanged
source, but cannot establish production readiness. Do not rerun either retained
launcher. See the two-attempt comparison below. No merge is requested.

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

## Authenticated preflight failure and correction

The attempt recorded in `/var/tmp/jarvis-pr169-evidence-29app0bh/report.json`
failed before staging inputs or starting a transient qualification unit. Its
launcher successfully authenticated and captured exit status 1; launcher stderr
was empty. Both launcher observations reported trusted STOPPED with the same
Guardian generation, the same failed task and one recorded provider call.

The cause is a qualification-client identity error. The installed status server
is byte-identical to `tools/autonomy_guardian_status.py`; its `status()` deliberately
returns UNKNOWN unless the kernel peer UID equals the configured operator UID.
The privileged helper called it as root (UID 0), although the configured owner is
UID 1000. No request field or sudo environment variable changes socket peer UID.

The corrected client uses a short-lived, credential-free child with the real
owner UID and primary GID, clearing supplementary groups when dropping from root.
It retains the system-manager peer check, fresh challenge, bounded response,
strict unique JSON and trusted STOPPED check. Neither the server nor Guardian
policy is changed. Worker identities cannot invoke the owner proxy.

Control flow in the exact failed helper establishes that the pinned package and
original report, installed 49-file code bundle / 52-entry manifest, original
failed-task/approval/spending rows, four-receipt count and protected-file reads
passed before the status error. Those intermediate results were not saved in the
old report. Full broker/Guardian audit checks and actual worker verification were
not reached; they must not be described as completed by that attempt.

The procedure now checkpoints each read-only check, records its phase and whether
launch was attempted, and collects independent failures before enforcing the
qualification gate. Successful journal evidence survives a later status error.
Before/after history and audit validation remain mandatory. Tests cover concurrent
preflight failures and prove that none can start the qualification service.

Additional live read-only review confirmed the current production hardening and
resource settings, installed sealed Python inventory, timezone/sandbox inputs,
owner socket permissions (root:aaron 0660), owner UID/GID 1000:1000, worker UID/GID
995:980, Guardian trusted STOPPED and active research/controller services. The
actual worker run is blocked by the execution boundary below; simulations and local
rehearsals are not production qualification. The original reports, failed task,
expenditure and all live installation state remain unchanged.

## Two-attempt production comparison, 2026-12-09

| Stage | First attempt (`29app0bh`, head `45f1901b`) | Second attempt (`chs17vb3`, head `ec22424c`) |
| --- | --- | --- |
| Owner launcher / administrator entry | Entered helper; exit 1 | Entered helper; exit 1 |
| Input and installed bundle checks | Passed before error; inferred from exact control flow | Explicit PASS |
| Original records / receipts | Earlier checks reached, intermediate snapshot not retained | All six journal checks and four receipts PASS before and after |
| Guardian status | Failed: root peer is not authorized owner | PASS as real owner UID 1000, trusted STOPPED |
| Audit chains, resources, policy, sealed Python | Not reached | All PASS |
| Immutable staging | Not reached | PASS |
| Actual worker | Never launched | UID 995, GID 980, no supplementary groups, then SIGKILL |
| Test/lint/format/security/compile | Not run | No qualification receipt; none established as run |
| Independent verification / negative controls | Not run | No evidence of execution |
| Preservation | Launcher observed unchanged STOPPED / failed task | Original rows, protected hashes and audit chains PASS; no new audit rows |

Second report SHA-256:
`141474e7ac0a14f9bb8fb125d0d35814030fc9c3603b315ce70dbe37c11448dc`.
Its root report records `qualification_exit_status=255`; the owner launcher
records exit 1. These are different process levels, not contradictory results.
`stderr.log` is empty. `stdout.log` contains only the worker-identity marker.
The host report has no `qualification` result: the checked result path did not
exist at collection time. A retained worker-output directory exists, but its
root-owned mode 0700 prevents owner inspection. No permission was changed and no
administrator command was requested to read it.

The system journal names `jarvis-pr169-qualification-rdotu59g.service`:
started 21:49:43.531272 UTC; killed at 21:49:44.439778 UTC, status `9/KILL`,
result `signal`, 908 ms wall time, 1.147 CPU seconds, 42.7 MiB peak memory.
This is not a 120/420-second timeout, a reported OOM kill, pytest rejection or
oversized-file failure. The nearby AppArmor denial belongs to a separate
`jarvis-adb-readiness.service` process, not this qualification unit. That existing
ADB monitor references an absent worktree; it was not changed during this task.

The installed Guardian is byte-identical to reviewed `tools/autonomy_guardian.py`
(SHA-256 `e329610146cabb4721b86bf9c99d582e13d0b3b6c65e69aa817536a878d3d03a`).
Its `watch()` checks STOPPED and calls `terminate_autonomy()` about every second.
That function executes `/usr/bin/pkill -KILL -u 995`, independent of service name,
network isolation or mount namespace. Read-only sampling of the running Guardian's
child processes directly observed that exact command. The historical journal
has no signal-sender identity, so sender-level tracing is not claimed; the installed
fence, observed command, state and timing establish the architecture conflict.
Guardian worked as designed. The owner-status correction also worked. The
qualification design was wrong to assume a credential-free worker was exempt.

## Architecture review and resolution boundary

| Boundary | Packaged rehearsal | Actual procedure / remaining requirement |
| --- | --- | --- |
| Guardian client | No privileged coordinator status check | Real owner peer required; fixed and observed passing |
| Guardian execution fence | Host UID 1000, outside worker fence | Host UID 995 deliberately killed while STOPPED; incompatible |
| Sealed environment | Same sealed packages; local flag skips trusted-path identity checks | Root inventory passed; worker-side check not reached |
| Resources and hardening | Local flag skips cgroup/capability/seccomp assertions | Parent properties matched; child kernel checks and nested sandbox unqualified |
| Source / Git | Packaged exact canonical bundle, disposable copies | Read-only staging passed; worker preparation/completion not established |
| Time zones / descriptors / file size / Git fixture | Unchanged source passes with 2 MiB scratch, FD 128, hidden real Git | Same code staged, but no actual-worker test result |
| Python time budget | Separate 120-second ceilings for baseline, candidate and negative control | Real Python task shares its deadline across baseline, model and candidate; separate timings are not end-to-end latency proof |
| Diagnostics | Local report readable | SIGKILL emits no traceback; unit result is essential; nested retained output currently administrator-only |
| Independent review | Receipt review plus semantic probes | Provenance review alone misses quoted/hyphen regression; no successful handoff implied |
| Qualification label | Explicit local rehearsal, environment not qualified | Source CI and rehearsal cannot replace actual constrained execution |

Both prior scripts therefore overpromised the relevance of packaged rehearsal.
Mocked host tests verified orchestration, not a running production Guardian;
the substituted success result could not expose the UID fence. Tests now name
that limitation and cover the real termination command, a failing execution
boundary and concurrent prerequisite failures. The host preflight records and
rejects the conflict **before staging or launching any worker**. Inactive, failed
or changed Guardian state is also rejected, never treated as an opportunity to
run. No exception, UID remapping, Guardian pause, fake approval, policy change or
diagnostic execution authority has been added.

The safe path for completing isolated verification is an independently isolated
test machine with the same sealed inputs, worker identity and approved kernel
limits. It must be labelled replica qualification, not execution on this STOPPED
production host. That infrastructure is not provisioned here: no QEMU, nspawn or
Podman executable is available, and the owner cannot access `/dev/kvm`.
Installing infrastructure or changing the qualification acceptance contract is
not implied by this diagnosis. Mapping host UID 1000 to namespace UID 995 would
not meet the actual host-identity requirement and is not proposed as proof.
Live execution remains dependent on genuine task-specific approval; diagnostics
must not resume Guardian or retry the speech task to qualify it.

The unexecuted kernel/identity/sandbox checks, actual constrained complete pipeline
and bounded end-to-end timing remain open, rather than being called fixed. There
is no evidence of further test failures from either authenticated attempt.
The existing four verifier fixes and 2 MiB allowance remain in draft source;
no production worker, budget, deadline or security policy change was made to
address this harness defect. Neither old launcher should be run again.

## Preservation and research evidence

The latest protected snapshots verify 84 operator audit entries, 9 admission audit
entries and 62 Guardian audit entries with unchanged tips. All four reconciliation
receipts retain fingerprint
`f141e82f2c3970a7799344a8ed776d32a9a0c9b9ed95acef8b697179ae642b3d`.
Original task, signed approval, reservation and expenditure rows are preserved;
the two historically absent journals remain absent. The original task still
reports FAILED and one provider call. Recorded expenditure remains $0.0287;
qualification made zero provider calls and changed no budget.

The latest read-only application status reports trusted STOPPED with unchanged
generation `aee59735-0fe0-4404-b227-f2f578cec6ce`. Research service is running,
controller timer is waiting, 198 discovery findings remain, with zero discovery
model calls. Latest review slice completed 19:32:05 UTC; the global six-hour
discovery interval explains the unchanged count during this investigation.
Research was never stopped or coupled to this failed qualification.

Original reports, packages, snapshots and launchers remain intact. A separate
`qualification-two-attempt-comparison.json` in the speech-task evidence directory
records report hashes, exact system journal events and the read-only boundary
finding. No installation, merge, activation, spending reset or paid retry occurred.

Validation of the execution-boundary correction: 174 focused Guardian/host/client
tests passed; full source regression suite passed **3,564 tests**, with 14 existing
skips and 170 passing subtests in 175.24 seconds. Ruff correctness/format,
high-severity Bandit and the unchanged product baseline passed. The existing
Starlette/httpx deprecation warning remains. These results do not certify the
blocked actual-worker pipeline. No new authenticated launcher was prepared.
