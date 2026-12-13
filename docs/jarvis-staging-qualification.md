# Isolated Jarvis staging and qualification

This implementation prepares a reproducible, on-demand QEMU/KVM VM. The approved
19 host packages, protective QEMU mask and first input media are now installed.
The first transaction stopped before VM start at an unconditional `reset-failed`
against an unloaded unit. That first transaction booted no guest. Later formal results are recorded by harness below.
The corrected, evidence-bound continuation requires a new exact-manifest approval. PR169 remains
unmerged; passing source tests never substitute for real guest evidence.

The production verifier candidate is `7bc60545058fdfe53cd16a9b4769840768105df0`.
Unchanged application source is `bfba07aaf56cc1fb9674269c53a0e3298e04db96`.
The installation manifest binds the separate staging harness commit, every input
byte and the explicit differences from the production entry point. Changes to
these identities require fresh preparation and evidence.

## Host investigation and authenticated inputs

Read-only inspection found Ubuntu 26.04 amd64, an Intel i5-7500T with four CPU
cores and VT-x, `/dev/kvm`, cgroup v2, about 30.7 GiB total RAM and 25 GiB available.
Over 700 GiB disk space was available before packaging. The owner has no KVM device
access. At original preparation QEMU and qemu-img were absent. The approved
staging package installation subsequently completed; exact-version inspection,
`dpkg --audit` and verification of all 19 packages pass. Libvirt was not installed.
No guest boot or production Jarvis configuration change was performed.

Production now runs kernel **7.0.0-48-generic**, systemd **259.5-0ubuntu3.4**, AppArmor
**5.0.0~beta1-0ubuntu7**, bubblewrap **0.11.1-1ubuntu0.3**, Python package
**3.14.4-1ubuntu0.2**, libc **2.43-2ubuntu2.8** and libseccomp **2.6.0-2ubuntu5**.
Both unprivileged user namespaces and AppArmor's user-namespace restriction are
enabled. Their restriction is retained. The production Guardian and research
services remain operational; staging never stops or reconfigures them.

The official Ubuntu image and manifest were checked against Ubuntu's signed
SHA256SUMS using the installed Ubuntu cloud-image trust keyring:

- Image: `ubuntu-26.04-server-cloudimg-amd64.img`, 845,607,424 bytes.
- SHA256: `28e6cfe70a195c262710462f8047639f7948b48adcb4a3f1417fe1a53850ab6d`.
- Manifest SHA256: `5f95eeb616f699c461e506ebf8d6203fb20e9ef8b694355108c90e7dcc74d926`.
- Signing fingerprint: `D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81`.
- Signature dated 4 December 2026. A moving download URL is not used as identity.

All **99 downloaded packages** (19 host, 80 guest) were independently matched to
SHA256/size entries in package indexes authenticated by Ubuntu-signed InRelease
files. The installation bundle retains those signed indexes and exact `.deb`s.
Host preparation installs nothing. Guest package resolution uses the **actual
image's dpkg status**, extracted read-only without mounting/booting it. The earlier
manifest-only simulation lacked dependency relationships and is not accepted.

The image contains newer systemd/AppArmor/kernel versions. Offline guest
provisioning aligns the entire required package closure, including
`systemd-cryptsetup`, then reboots **the guest only** into kernel 7.0.0-48. Every
pinned version, kernel configuration, bwrap binary/profile, namespace sysctl and
AppArmor activation must match before qualification. There is no fallback to a
newer kernel or weaker global sysctl.

The image also assigns UID 995 to `messagebus`. Only in this fresh guest, after
its service/socket are stopped and quiescence is verified, that account is moved
to unused UID 990 before the kernel reboot. Jarvis then receives its real worker
UID:GID 995:980, integration 994:979 and owner 1000:1000. A collision or unexpected
identity blocks provisioning. No host account or group changes are proposed. Public directory ownership, modes
and the production worker’s traverse-only ACLs are also captured and reproduced;
the guest does not substitute broadly readable home directories.

Public input/provenance reports are under
`~/.local/share/jarvis-release-preparation/alpha52/staging-implementation/`.
They are separate from production journals and the original speech-task evidence.

## Concrete implementation

| Component | Source and responsibility |
| --- | --- |
| Contract and offline model | `supervised_development_staging.py`: immutable limits, 21 scenarios, strict prompt/model binding, bounded tokens, timeout, one call |
| Input authentication | `supervised_development_staging_assets.py`: Ubuntu signatures, image checksums, signed APT index chain and package digests |
| Read-only image inspection | `supervised_development_staging_image.py`: bounded standalone QCOW2 reader; no mounts or execution; rejects backing files/unsupported features |
| Reproducible input package | `supervised_development_staging_prepare.py`: exact committed source, verified public dependencies, code-only retained candidate, immutable input inventory |
| Guest OS bootstrap | `supervised_development_staging_bootstrap.py`: offline package closure, UID collision handling, exact kernel reboot, parity gates, failure reporting |
| Fresh protected guest | `supervised_development_staging_guest.py`: real units, fresh keys/policies/journals, sealed source snapshots, real Guardian migration, measured fixture entry |
| Real-process scenarios | `supervised_development_staging_scenarios.py`: genuine guest signatures, SO_PEERCRED IPC, controller/worker/Guardian processes and durable results |
| Independent semantic oracle | `supervised_development_staging_oracle.py`: sandboxed comparison of original and retained speech behavior; no rewritten task outcomes |
| Infrastructure and collection | `supervised_development_staging_host.py`: explicit approved installation, hardened QEMU, backing-chain validation, fresh overlays and retained transactions |
| Bounded artifact/evidence I/O | `supervised_development_staging_io.py`: exclusive writes, no-follow copy/extraction, inventory verification, framed source/run-bound serial evidence |
| Human/machine reports | `supervised_development_staging_report.py`: all 21 results, missing stages NOT_RUN, escaped optional details, explicit simulated/actual cost distinction |

The old `.service.example` is illustrative only. The actual unit is generated by
`vm_unit()` with fixed arguments, a validated VM UUID and approved immutable input
paths. No shell command or QEMU option can arrive from a candidate or guest report.

## Isolation and unchanged limits

| Boundary | Configuration |
| --- | --- |
| Guest | 8 GiB RAM, four vCPUs, no swap, 64 GiB virtual disk |
| Host QEMU service | Separate dynamic identity, KVM only, 10 GiB RAM ceiling, swap zero, CPU 400%, CPU weight 10, 512 tasks, one VM at a time |
| Guest controller/worker | Existing 4 GiB RAM, zero swap, CPU 400%, 512 tasks and all production unit hardening |
| Task budget | Separate staging ledger: $1 total, $0.25/task, one call/task, no refill; **actual external spending $0** |
| Task deadlines | Model 120 seconds; mobile verification 300 seconds; combined 420 seconds; Python keeps its existing shared 120-second task deadline |
| Python sandbox | 2 MiB verification-only file allowance; 1 MiB development/generated-file/combined-patch limits; FD cap 128 |
| Mobile sandbox | Existing separately reviewed mobile build file/descriptor limits remain unchanged; no changes to `supervised_development_mobile.py` |

The VM has no NIC, host network, port forwarding, 9p/virtiofs, shared directory,
clipboard, guest agent, SSH-agent forwarding, USB passthrough or Docker socket.
Production homes, credentials, Guardian/broker state and sockets are inaccessible
to its host process. No production database, journal, signing key, approval or
spending record enters the VM. Only the pinned canonical source, its one pinned public product baseline and explicitly
inventoried sealed dependencies are imported on a read-only ISO.

The initial approved installation added 19 packages with no upgrades/removals.
This revision has no host package installation path: all 19 exact installed
versions and files must verify before continuation. QEMU is
`1:10.2.1+ds-1ubuntu3.4`; cloud-image-utils is `0.33-1build1`. Maintainer-script review
found that qemu-system-common could start `qemu-kvm.service` and change host KSM.
The reviewed installer therefore masks **that new unit only**, before installing
packages, and verifies KSM remains unchanged. It does not restart Jarvis services,
modify host sysctls, add networking, reboot the host or run autoremove. Package
failure preserves the transaction; it never guesses at a package rollback.

The initial package/kernel image is frozen before creating Jarvis owner keys or
journals. Each scenario gets a new overlay and a fresh test realm. Within a
scenario, restart/STOP tests retain the same journals, reservations and keys:
there is no reset or refill. Previous images/evidence are never overwritten.
Future reviewed manifests have separate digest-named asset directories and reuse
verified installed VM packages. Retained incomplete work blocks automatic replay.

A 40-minute per-VM infrastructure cap covers provisioning/reboot/collection, not
a task deadline. Free RAM/disk and production service state are checked before
each run. Low resources block additional runs rather than purge evidence. KVM is
required; software emulation is not an accepted isolation or timing substitute.

## Genuine lifecycle and explicit test differences

The fresh guest installs the unchanged production broker payload from PR169 plus
separately fingerprinted staging modules and one staging entry wrapper. It uses
real systemd units, status/operator/admission sockets, kernel peer credentials,
source readiness, Guardian leases, controller journals, UID/GID dropping, sealed
Python/mobile verifiers, independent review and protected local result handoff.
The controller's production source is never patched to skip a check.

A fresh guest P-256 private key belongs only to guest UID 1000. Its SHA256 public
key identifier is enrolled in the fresh guest policy. The real owner-side process
signs bounded offers using the normal signature domain. No production signature
is fabricated, reused or imported. The gateway's existing authenticated Guardian
status client is exercised as the actual guest owner, including the PID1 socket
and challenge checks that the earlier rehearsal missed.

Only the worker's provider transport is replaced by a root-owned offline fixture.
It is bound to the exact task, source, prompt hash and model, and refuses unknown
requests. The unchanged readiness check requires a nonempty credential field;
the guest supplies the explicitly nonfunctional string
`staging-offline-no-provider-credential`. This is not a provider credential. No
provider SDK call or network fallback is used, and there is no network device.
The fixture cannot modify admission, review, spending or Guardian enforcement.

The driver signs test tasks automatically **only inside its fresh VM test realm**.
This grants no ability to approve a production improvement. Result preparation
confers no merge, signing, publication, deployment or OTA authority. The production
failed task, genuine signed approval and expenditure are never changed or replayed.

## Qualification and honest reporting

All 21 scenarios are enumerated in the contract and implemented as real-process
handlers. A source test cannot mark a scenario qualified. The campaign requires:

1. Fresh trusted STOPPED state and no worker; authenticated owner status.
2. Unsigned, wrong-key and altered-scope rejection without execution.
3. Cross-environment policy/key rejection.
4. Genuine guest owner signature through admission and a task lease.
5. Actual worker identity, executable, supplementary groups, cgroup, NNP,
   capabilities, seccomp, namespace and AppArmor observations.
6. Unchanged canonical source passing every mandatory Python baseline stage.
7. Real candidate generation, verification, independent review and local handoff.
8. A deliberately defective edit rejected by unchanged tests.
9. Retained code-only speech changes compared with an independent semantic oracle.
10. Duplicate approval and controller restart without a second model call.
11. Emergency STOP terminating the worker and descendants.
12. Revocation blocking queued work and preserving interrupted reservations.
13. Coordinator interruption/recovery without uncertain replay.
14. Exact reservations, total/per-task ceilings and no automatic refill.
15. Model timeout and durable task deadline enforcement.
16. Actual file/descriptor boundaries and oversized generated-edit rejection.
17. Independent rejection of tampered evidence.
18. Multiple offers and a separate real model-free research process while work is active/queued.
19. Live journal-derived progress, failure state and accurate simulated expenditure.
20. Both restricted phone/Watch profiles through existing tests, lint, unsigned
    builds, product baseline and independent review within 120/300/420 limits.
21. Final STOP, verified guest audit chains and retained evidence.

The ordinary pipeline's treatment of the retained speech candidate is reported
separately from the semantic oracle. The oracle must detect the known quoted and
hyphen regressions; it never changes a historical result or pretends an ordinary
check caught a gap it did not catch.

Root observes worker processes independently. The serial evidence stream binds
run ID, source, scenario, sequence, byte length and digest. PASS requires complete
passing assertions, a clean VM exit, confirmed STOP and zero actual expenditure.
Partial output, mismatched evidence, failed cleanup, OOM, signal, timeout or missing
final output blocks qualification. Host logs, console, raw serial data and full
guest disk are retained even when guest provisioning fails. Guest output is data,
never executed or mounted on the host.

The HTML report shows all scenarios, durations and readable failure locations;
JSON retains detailed technical evidence. Simulated costs are never represented
as production expenditure. VM qualification is replica evidence, not hardware
attestation, real-provider performance proof, Android UI/physical-device testing
or production rollout authorization.

The app still needs understandable failure explanations and live engineering
progress. This remains an explicit product follow-up; this staging change neither
redesigns nor installs the app and does not claim raw JSON satisfies that need.

## Approval and reuse

Complete preparation, negative tests, repository regression/security/baseline
checks and source review first. The owner then approves one exact installation
manifest and staging harness commit for:

- Verification and reuse of the already installed 19 packages and existing QEMU mask; no host package installation.
- The dedicated on-demand VM resources and immutable source/dependency inputs.
- Automated guest provisioning and all 21 isolated offline qualification scenarios.
- Private retained evidence and the readable qualification report.

One administrator authentication performs that bounded operation. No production
Guardian/broker/backend update, production task, paid call, PR merge, application
installation, signing or release is included. After the real guest campaign,
review its actual evidence before considering PR169 merge or any production
correction installation. A future candidate gets a new reviewed manifest and
fresh source-bound qualification; existing evidence is preserved.

References: [QEMU security](https://www.qemu.org/docs/master/system/security.html),
[Ubuntu cloud images](https://cloud-images.ubuntu.com/releases/resolute/release/),
[Ubuntu QEMU](https://ubuntu.com/server/docs/virtualization-qemu/).

## Preparation checks

Repository regression before the final packaging refinements: **3,620 passed,
14 existing skips, 170 subtests passed**. Subsequent focused preparation tests
cover the refined boundaries; final GitHub CI checks the exact pushed source.
The final focused suite has **65 passing tests**, including private file creation
until writes complete, interrupted-write permissions, secondary diagnostic
failures, failed process observation and preservation of completed coverage when
the final host check fails. CodeQL's initial permissive-creation finding was
corrected in source; no alert suppression or verification exemption was added.
Ruff correctness/format, high-severity Bandit (including the new staging tools)
and the unchanged product baseline passed. The existing Starlette/httpx
deprecation warning remains. A disposable single-commit Git snapshot passed the
existing sealed-snapshot validator without copying unrelated source history.

These results qualify source preparation, not the guest kernel/process lifecycle.
The 21 VM scenarios remain explicitly NOT_RUN until infrastructure approval.


## Retained installation and lifecycle correction

Original source: `ced7f58d3767cb523e8b848e20ed37bd9bb03d8b`.
Original manifest: `5d9290984accfedaf34176fdb25a68ee9d2e09ca7cfd9f7c1bc6fb58d884ae9a`.
Transaction: `75913a7c-77a3-427f-a56c-8975de2c9e63`.
The original report and input bundle remain unchanged. Public evidence confirms
package setup and ISO creation completed, while the runtime unit has no invocation
or execution start timestamp. Root-only image/seed details are verified inside
the proposed continuation before any archival or new execution; they are not
claimed inspected by the unprivileged preparation process.

The correction handles service state explicitly. It resets only an observed
failed unit; absent/inactive/unloaded units need no reset. Active or transitioning
units block preparation. Failed bus access, permissions, timeouts, malformed
properties or masked/error states never become benign absence. QEMU uses
`Type=exec` and `RemainAfterExit=yes`: its invocation-bound exit status is collected
before explicit stop, rather than lost to systemd garbage collection. An absent
unit's default zero status never proves successful execution.

The remaining pipeline audit also corrected:

- Early image/seed/service preparation is inside the diagnostic boundary, with
  phase-specific reports and retained disks even when the base guest fails.
- Image helpers have unique transient names and independent manager-enforced
  deadlines. Cancellation cleans up owned units; preparation does not stop a
  pre-existing active VM. DynamicUser work directories inherit the private state
  directory's host-side identity, including id-mapped ownership.
- Both guest serial writers disable terminal output processing and handle partial
  writes. Real pseudo-terminal tests enforce exact framed bytes with ONLCR initially
  enabled. No checksum normalization or integrity exception is introduced.
- Partial base evidence is rejected; active disks cannot be archived; HTML reports
  expose escaped infrastructure failures even when every scenario is NOT_RUN.
- Exact package reuse rejects version/set changes and performs no package reinstall.

`supervised_development_staging_recovery.py` binds continuation to the exact
original report, source, manifest, runtime-unit digest and transaction. At the
privileged boundary it verifies the original authorization, complete installed
bundle, input ISO, image-chain evidence, quiescent never-started unit and expected
unbooted work files. Extra boot/output files, changed evidence or missing state
block recovery. The old work directory is atomically archived in the **new**
transaction with before/after fingerprints; original transaction files are never
changed. The reboot-aware journal described below replaces the old blanket destination-exists
rejection. Completed preservation is reverified and reused; missing or changed
receipts block continuation. Installed packages and the existing mask are reused.

Preparation validation includes **99 passing focused tests**, with an explicitly
opted-in real user-manager rehearsal using only short-lived `true`, `false` and
`sleep` services and one never-started temporary unit. It covers absent, loaded
inactive, failed, active, retained successful exit and automatic unloading. These
VM-free tests neither grant production authority nor stand in for guest evidence.
The ordinary CI run skips only that new opt-in user-manager test; existing required
verification tests remain unchanged. The independent guest campaign is still
pending approval and may identify additional runtime failures, which must remain
BLOCKED with complete evidence.

New transactions expose host-created JSON, serial and text diagnostics to the
owner without another privileged collector. Base failures are included in the
top-level report. Retained guest disks/test keys and the original transaction's
permissions stay private and unchanged. Archival also handles the real systemd
StateDirectory link into `/var/lib/private` and fsyncs both directories after its
atomic rename. The serial regression uses `poll`, preserving its bounded wait
when a large regression suite has descriptors above `select`'s fixed FD_SETSIZE;
this changes no worker descriptor or resource limit.


## Reboot-aware continuation (kernel 7.0.0-48)

The unexpected power loss booted the already installed 7.0.0-48 kernel. It also
removed `/run/systemd/system/jarvis-staging-vm.service`, as expected for volatile
runtime state. The earlier kernel-43 approval is not reused. The revised manifest
pins the new guest-only kernel package closure, matching host kernel configuration,
sealed dependencies, source, input ISO and public sandbox configuration. No host
upgrade, kernel change, reboot, package reinstall or production installation is
part of this continuation.

`supervised_development_staging_journal.py` stores source/manifest/media/image,
limits, kernel, owner identity and transaction UUID in a root-owned SQLite journal.
FULL synchronization and a hash-chained event/head transaction make each intent
and result durable before the next effect. Parent directories and published
artifacts are synchronized. Original records are append-only; mutation, identity
changes, changed completed artifacts, unknown work or incomplete evidence block.
Each invocation requires fresh local owner administrator authentication. There is
no automatic boot service or retained authority to resume after reboot.

`supervised_development_staging_campaign.py` separates pure preparation from guest
execution. Copies, unlaunched setup and image conversion can resume after fresh
authentication, preserving incomplete artifacts. Every guest start is preceded by
one durable launch intent. A crash after that intent is **uncertain execution**,
even if no process or runtime file remains. It is never relaunched automatically.
Verified terminal host status plus complete source/run-bound serial evidence may
complete a lost checkpoint without executing anything. Otherwise the scenario is
permanently blocked and all later scenarios remain `NOT_RUN`. An
interrupted base preparation blocks its dependent scenarios. A new campaign for
an interrupted execution requires a newly reviewed manifest and fresh test realm.

Completed stages are reverified and reused, including the original unbooted-state
preservation. The original transaction is never edited. A durable rename with a
lost final receipt can be adopted only when its saved before/after inventory and
original evidence still match. Later working files are never attributed to an
earlier completed stage. Unknown active processes block; only a process matching
the durable launch descriptor and exact approved QEMU argv may be stopped during
recovery. No stopped or missing process is treated as successful completion.

Runtime service reconstruction uses `vm_unit()` from the pinned verified source,
with the new run UUID and immutable input paths. It never executes a recovered
unit supplied by a guest. Existing runtime definitions must be root-owned and
match an already verified descriptor. The original expected unit is retained as
source material with its historical SHA256; its absence after reboot is explicitly
recorded as absence, not fabricated historical observation. The historical report,
source, manifest, seed identity, image chain and retained media must independently
prove that original attempt did not boot. Successfully stopped runtime definitions
are retired only by exact digest, allowing the next campaign to start cleanly.
All descriptors, terminal observations and historical evidence remain retained.

The pipeline audit also aligns dependency simulation with the actual guest:
extract `/var/lib/dpkg/status` from the authenticated image, disable repository
sources, simulate only the pinned local packages and reject missing dependencies
or removals. Host APT indexes must not influence this offline rehearsal. The
verified ISO is prepared without root and inventoried rather than regenerated
inside the installation transaction. No preparation test claims that successful
APT simulation proves the guest has booted or completed provisioning.

### Evidence boundaries

- Implemented: durable checkpoints, interrupted-launch fencing, authenticated
  recovery, source-bound runtime reconstruction, exact package reuse, kernel-48
  input preparation, retained diagnostics and all existing 21 scenario drivers.
- Source-tested: process SIGKILL before/after intents, effects and commits; SQLite
  rollback of an interrupted transaction; changed identities, history and artifacts;
  duplicate execution rejection; missing runtime files; completed-stage reuse;
  interrupted rename adoption; service retirement; and strict service-state/error
  handling. The opt-in user-systemd rehearsal runs on kernel 7.0.0-48 without a VM.
- Actual VM qualification: **0/21, NOT_RUN**. KVM boot, guest provisioning, actual
  worker/kernel parity, unchanged-source Python and mobile verification, lifecycle
  timings and all 21 real-process outcomes still require the approved privileged
  campaign. Source tests and static security analysis cannot substitute for it.

The new launcher keeps default operation read-only and pins the exact source
archive and manifest. One approved administrator command performs all protected
preflight checks, verifies the original private image/seed and infrastructure
marker, preserves the predecessor once, reconstructs the service, and runs the
isolated campaign. Early failures receive their own retained launcher log; each
attempt receives a new report. No production installation or authority changes
are authorized by a staging PASS. PR169 must remain unmerged until actual guest
qualification evidence is obtained and reviewed.

### Crash recovery and trust boundary

The host writes and checks the private owner marker before launch. It commits
LAUNCH_INTENT with SQLite FULL synchronization, then exclusively writes and
synchronizes a matching launch record in the evidence directory before asking
systemd to start. A crash between the two records consumes that launch. A
surviving file with no matching intent blocks recovery. The journal has no
generic retry callback. Preparation retries are limited to copies, preservation,
conversion and cleanup. Missing or invalid terminal proof permanently fences the
scenario. Cleanup has a separate checkpoint. Stop failures, unknown work and
marker mismatches halt the campaign without allowing another start. A completed checkpoint is
revalidated without touching the working directory of a later run.

The first failed assertion, security check, infrastructure or cleanup failure
stops the campaign. Only a verified success can advance. The journal's
`campaign_stop` intent is a permanent stop even before cleanup commits.
Fresh authentication allows verification of earlier receipts and completion
of pending ownership-checked cleanup only. It cannot retry the failed guest
or advance to later scenarios. The attempt report identifies the failed
scenario and its evidence directory. Raw serial data, original reports,
diagnostics and retained disks stay separate from the attempt summary.
A failed base leaves all 21 scenarios unrun. Another qualification run
requires a newly reviewed campaign.

The host OS, administrator, protected directories and storage durability are
trusted. SQLite integrity checks, triggers, the local SHA256 chain and the second
launch record detect partial damage and inconsistent rollback. They provide no
external authenticated anchor. A privileged root user can replace the database,
recompute the chain, change code and evidence together, or restore an older
consistent snapshot. The design cannot guarantee replay prevention after such a
rewrite or total rollback. If host integrity is in doubt, stop and reconcile
against independently retained evidence before authorizing any fresh campaign.

The base guest runs an additional mandatory systemd probe on either side of its
existing kernel reboot. It uses the authenticated source to publish the same VM
unit without starting a nested guest. It checks the loaded fragment, absence of
overrides and inactive state. After reboot the volatile file must be absent,
the boot ID must differ and reconstruction must match the persistent descriptor.
The probe retires the unit and the host checks the serial proof against its own
launch digest. Only an approved real VM run can qualify this behavior. The local
crash matrices use fault injection with reopened journals and a synthetic guest
transport alongside real subprocess termination and user manager tests.

### Guest package readiness and failure evidence

The retained bootstrap log from commit `1a745bfe7b` records APT exit 100
with `Pathname to install is not absolute 'libc-dev-bin_2.43-2ubuntu2.8_amd64.deb'`.
Although every argument used an absolute ISO path, APT skipped acquisition
under `--no-download` and the archive cache lacked the named file. The image's
APT binaries reproduced this error during conversion of the resolved plan to
dpkg arguments. Ordinary simulation had passed because it ends before that step.
Preloading a dedicated verified cache eliminated the error with downloads still
disabled. Both the dpkg log and status database matched the initial image exactly.
Cloud-init received SIGTERM during shutdown after the package failure.

The builder checks the signed image's actual user-data schema. Network settings
stay in the NoCloud network configuration and guest cloud.cfg.d file. The
user-data schema rejects a top-level network key. The guest has no network
adapter. Both the final service and cloud-init's single-process service must
finish before the package transaction starts.

The builder extracts apt-get and both APT libraries from the authenticated
image into a network-isolated sandbox. APT simulation must match every target
version. A second trace prints the would-be dpkg vectors with no working dpkg
binary present. Every changed archive must appear exactly once by its absolute
cache path, followed by pending configuration. The sandbox uses host support
libraries and no guest hooks. Only a live guest can exercise maintainer scripts.
The real guest retains native package locks and never uses APT debug mode.
It verifies each archive digest after copying from authenticated media and
again immediately before installing. Cache reuse and extra files are errors. The clean QEMU exit records
transport shutdown only. None of the 21 qualification scenarios ran.

The revised seed queues a separate oneshot service without waiting in
cloud-init. Preparation and qualification both run after cloud-final. The
post-kernel-boot service is wanted by cloud-final itself, avoiding an ordering
cycle with multi-user.target. The guest stops APT timers before checking readiness.
Readiness checks cloud-init completion, timer and service inactivity, advisory
locks and the dpkg audit. APT still takes its own locks. No process is killed
to free a lock and no package manager lock is deleted. The package intent is
exclusive and durable before invoking the installer. Failure consumes the realm.

Preparation extracts the signed base image's package status without mounting
or starting it. The package plan pins the initial versions, target versions,
expected changes and required maintainer tools. Both preparation and the
fresh guest check all simulated unpack and configuration operations. The
guest verifies boot mounts, free space, installed status, versions, kernel
image and initrd. Simulation cannot test package maintainer script execution.

The guest keeps complete stdout and stderr in separate files per bootstrap
command. The bootstrap log indexes those files. Failure frames carry byte
counts, hashes, tails and full base64 streams up to 128 KiB per stream.
Longer streams remain complete on the retained disk. The host distinguishes
VM transport status, failed command status and the overall stage exit.
A blocked campaign prints its report path and exits unsuccessfully.

A new manifest must authenticate the previously stopped campaign, its
read-only journal, the original archive and the old launch and failure
receipts. It reuses the preserved archive in place. It never attaches the
failed overlay, restarts the old realm or replays its package operation.

### Offline network readiness

The base launched from `f2467be2f5` stopped before package installation.
Its 2,609-byte cloud-init status recorded `degraded done` with no active
stage. Both recorded recoverable messages describe the same failed
systemd-networkd-wait-online invocation. Ubuntu cloud-init 26.2 treats
every nonempty bootcmd as a reason to wait for a network. The old seed used
bootcmd to stop timers on a machine with no network adapter. The network
stage lasted 121.6 seconds. Cloud-init returned 2 and the gate correctly
blocked all scenarios. Two authentication reports refer to one launch.

Both seeds now use inline files. The init stage disables periodic APT
before timers.target. The guest also stops the timers, checks the effective
configuration, confirms service inactivity and probes the native locks.
The loopback interface is optional in Netplan. DHCP and link-local address
assignment are disabled. QEMU still attaches no network adapter. Any other
interface blocks package work. The builder tests both seeds and a bootcmd
control with the image's cloud-init decision code, Netplan renderer and
generator in a private network namespace using host support libraries.

Every nonzero status blocks the run. Successful status must still identify
NoCloud, completed stages in order and no errors, including stage-local
recoverable errors. The original failure's serial data and both reports
are pinned. Protected preflight verifies the stopped journal and ownership
marker and records the first digest of the private failed overlay. It never
opens that overlay as a guest filesystem. A fresh, separately approved VM
is necessary to verify live service ordering and actual package installation.

### Runtime prerequisites after the first scenario bootstrap failure

Campaign `6e6f4687-2028-499b-bb92-77c5e69125e6` prepared its base and stopped
before running the first scenario body. The traceback points to the production
verifier's first check on `LOCK_PATH`. Its module came from the ISO.
Rock Ridge recorded UID and GID 1000 on the mount root, source directories
and lock. The first rejected ancestor was `/mnt/jarvis-input`. Read-only
mounting does not satisfy root ownership. The verifier remains unchanged.

The builder now explicitly sets ISO UID and GID zero and reads the actual
Rock Ridge listing back. The guest uses the installed broker package for the
worker verifier. It checks the module origin and verifies the installed lock,
the sealed tree and the interpreter. Offline input preparation also checks
the packaged interpreter and standard library against the existing production
digests. The additional guest archives include the development configuration
and ensurepip files missing from the earlier package set. A fresh base is
required. No package is installed on the host by this correction.

Before dispatch, each guest verifies its identity, offline network, AppArmor
profiles and kernel policy, dedicated accounts and ACLs, payload digests,
canonical checkout, immutable Git snapshot, Python and mobile environments,
private evidence directory, and staging key binding. The key check derives
only the public fingerprint as the guest owner. It signs nothing. Service
startup occurs only after these checks and a trusted STOP. The guest waits
for the new Guardian generation, checks the effective systemd limits and
socket metadata, and exercises read-only owner IPC. Admission and publication
do not receive test requests during preflight. Worker-only kernel restrictions
and actual task side effects still require the isolated lifecycle scenarios.

A failed gate records the named check in the guest and reports the error
through the bootstrap evidence channel. All 21 successful results require
a runtime readiness assertion. Historical verification binds the prepared
base, the single blocked scenario, both launch descriptors, the read-only
checkpoint chain and the terminal stop. The failed guest is never rebooted.
Private disks are fingerprinted during protected preflight. Public evidence
and non-privileged tests alone cannot certify private state or a new VM run.

## Runtime audit after the blocked driver launch

The retained first scenario for dcac2ddc-36bb-4b70-a53c-b1597413dd6c
reported a duplicate keyword in the event recorder. An assertion, a diagnostic
and its exception handler all passed a payload field named `name` to a
method whose positional argument already used that name. The final exception
obscured earlier failures. The previous guest passed preparation and reached
driver dispatch. No scenario or successful emergency stop can be inferred
from that traceback. Keep both launch witnesses and the blocked result.

The event kind is positional only. Each frame binds the run, scenario, source
and sequence. Success requires the eight readiness checks, a bound staging
owner fingerprint, successful assertions, both ordered diagnostics, consistent
counts, a final trusted STOP and zero external spend. Failure handling attempts
STOP independently of collection. It retains the primary failure, cleanup and
diagnostic errors. After a partial write it never resumes that stream. The
guest retains exclusive local failure evidence if the filesystem permits it.
The host treats missing or inconsistent evidence as blocking even on VM exit 0.

The driver consumes UUID-suffixed diagnostic files from the worker, checks the
worktree and file identity, and distinguishes failed tests from missing test
execution. Task results are checked against signed grant, lease, cost and
review records. The final audit uses the existing read-only chain verifier
while the broker owns the writer locks. Bounded admission does not create a
legacy grant. The isolated research child creates a fresh Governor journal,
takes one real scheduled slice and verifies its source. It never points to a
production journal. An explicit restart waits for controller quiescence. Only
the deliberate kill scenario can clear an observed signal-9 failure.

### Repeatable unprivileged checks

Run the staging pytest modules, including the driver contract and the synthetic
campaign recovery matrix. Also run Ruff and
`mypy --explicit-package-bases --check-untyped-defs --follow-imports=silent --ignore-missing-imports --no-incremental tools/supervised_development_staging*.py`.
The contract statically binds every direct driver method call, dispatches all
21 scenarios and injects diagnostic failure in each. It exercises temporary
Git trees, fresh test keys, signed grants, SQLite, test target selection, edit
application, verifier output parsing, receipt review, serial framing and
host reporting. Service, privilege, IPC, kernel, verification command and
clock substitutes cannot establish VM execution, semantic correctness,
actual timings or the absence of production effects. Never import test
outputs into a campaign journal.

## Bounded guest diagnostics

This mode requires separate approval of the packaged diagnostic launcher,
its SHA256, the reviewed source and the installation manifest. Preparation
with both `--continue-predecessor` and `--diagnostic` generates a fixed
launcher accepting only `--diagnose`. The owner authenticates once with
the hash-checking command in the private review package. No guest, host
installation or new execution authority follows from preparation.

* Bind one approval and one local authentication to a single-use campaign
  identifier, exact source, input hashes, launcher, ordered probe inventory,
  resource ceilings and evidence schema. Expire the grant 60 minutes after
  authentication. Allow at most one fresh base preparation with one guest
  reboot and four sequential, disposable guest overlays, each used once.
  Never reboot or update the host. Stop on the earlier of a per-probe limit
  or the campaign deadline.
* Limit the base to 15 minutes. Use a 5-minute overlay for installed imports,
  paths, UID/GID, permissions, AppArmor, namespaces, sockets and service
  properties. Use a 10-minute overlay for test-key signatures, broker framing,
  STOP and revocation. Use a 10-minute overlay for offline Python checks,
  diagnostic transport, rejection and protected result reading. Use a
  20-minute overlay for the sealed mobile toolchain, unsigned builds and
  evidence handling. Reserve no extra execution time for tasks. Keep the
  120/300/420-second ceilings and all existing resource and file limits.
* Use 8 GiB guest memory, four vCPUs, 10 GiB host ceiling and worker limits
  of 4 GiB, zero swap, four CPU equivalents and 512 tasks. Preserve 128 Python
  verifier descriptors, 1 MiB development and patch limits, and the 2 MiB
  Python verification allowance. Preserve the sealed mobile profile. Use a
  fresh guest-only identity per overlay, one deterministic substitute call
  per test task and the existing simulated reservation caps. No provider
  connections or real spending, network adapter, shared host directory,
  production key, credential, journal, approval or publication authority.
* Enumerate expected negative tests in advance. Collect independent passive
  observations in one bounded snapshot. No interactive privileged shell,
  runtime edits or arbitrary new probes. Record intent before each effect
  and record stdout, stderr, traceback, timing, process identity, systemd
  results, journal hashes, final STOP and cleanup proof. Retain raw evidence
  alongside a readable report. Stop on the first unexpected result, missing
  evidence, security failure, timeout or uncertain effect. Mark later probes
  NOT_RUN. Never repeat a probe, recover an uncertain launch by re-executing
  it or continue with different code under the same approval.
* Isolate this evidence from normal qualification. Diagnostic success cannot
  credit any of the 21 scenarios. Any corrected package needs new review and
  explicit approval for formal qualification. Real private disk and journal
  integrity, KVM, guest service reconstruction, kernel enforcement, live
  peer identity, process termination and actual verification deadlines remain
  protected checks.

### What runs and what the report proves

A root-owned exclusive intent in the evidence directory consumes the
source and media scope before protected preflight. The host also refuses
a previously used asset directory. Every launch retains its independent
journal intent and synced witness. Interruption, missing evidence and
failure consume the scope. Preserve the directory for inspection and seek
fresh review of a new scope before another run. The hash chain assumes
trusted host root and durable storage as described above.

The infrastructure overlay uses a restricted dynamic UID to run the exact
21 driver contracts with disposable ledgers and controlled substitutes.
Their ordered pytest markers establish fixture coverage. The remaining
overlays use guest-only signed requests and the offline transport. The
broker allows four synthetic grants with one in-flight call and three queued
revocations. The Python overlay checks an accepted candidate and a rejected
defect. The mobile overlay checks both unsigned targets. Every guest repeats
the infrastructure checks before dispatch. The 60-minute aggregate includes
preflight and transitions, so each phase can have less time than its cap.

The host saves serial frames, journal transitions, systemd observations,
JSON and a readable HTML summary. Private guest disks retain command intent,
output bytes, exceptions, operation checkpoints and cleanup observations.
Missing terminal evidence blocks completion. The only positive diagnostic
outcome is `DIAGNOSTIC_COMPLETE`. The formal reader rejects diagnostic
events, including relabelled final statuses. Formal qualification stays
`NOT_RUN` with zero credit. The diagnostic report cannot authorize any
production operation.

## Owner IPC after the first bounded diagnostic

The December 13 diagnostic on `69e0263fe950dce27120307c670077c8362a23ff`
prepared the base and completed infrastructure. Serial evidence shows two
rejection probes, five correctly denied requests and three further published
offers before a status read failed. The operator client had read a four-byte
reply header and passed its length to the broker's inbound request reader.
That reader enforces 8,192 bytes. The operator can return up to 65,536 bytes.
The failure occurred on the sixth offer, before a positive authorization or
worker call. STOP was confirmed. The missing planned grant and call counts
were consequences of early termination.

The staged client now enforces the separate request and response constants
from the existing broker. One three-second budget covers the complete reply,
including its header. The guest still checks the fixed systemd socket and
its kernel credentials before sending. Invalid envelopes, duplicate fields,
unavailable replies, oversized pages and incomplete reads cannot establish
success. A failed exchange must never trigger an automatic resubmission.

The driver contracts use private Unix socket pairs, the broker's actual frame
handler, audited dispatcher and disposable signed grants. Guest roles are
simulated inside the test ledger after checking the local kernel identity.
Separate tests exercise a real untrusted Unix peer, fragmented child-process
delivery, protocol bounds and the six-offer regression. Tests run without
production endpoints, credentials or service changes.

Keep the earlier infrastructure report, serial stream and matching launch
records as historical diagnostic evidence. The scope binds the source,
media, operation inventory and fresh guest identities. Correcting either the
driver or its packaged contracts changes that binding. A different manifest
requires a fresh base and infrastructure checks. Never copy a successful
phase, reuse an old guest or resume the consumed approval. Formal qualification
remains NOT_RUN.

## Positive fixture verification and failure evidence

The Python probe requires two distinct grants and two offline calls. The first
task must pass unchanged-source checks, candidate checks, independent review
and protected handoff before the deliberately defective task can start.
If it fails, cleanup must still report incomplete accounting. Read the first
failed assertion before interpreting the final counters.

On harness commit `8e6cd51712ee7d600fb2dc291be9c7b1a868ee22`, the first
task was recorded as failed after one completed fixture call. The exported
report did not include the private rejection receipt. An offline reproduction
with the packaged canonical tree and sealed verifier passed the baseline,
candidate tests and lint, then failed Ruff formatting. The deterministic
edit left only one empty line between the final class and a module comment.
Adding the second empty line passed every check and independent receipt
review in that reproduction. This is local test evidence. The original
guest's private exception remains unobserved.

Driver contracts now include the repository's Ruff configuration and run the
real formatter in check-only mode on disposable Python sources. Tests also
inject the original bad edit, check for an immediate block, require incomplete
accounting and verify that no second grant is attempted. The two mobile
fixtures are checked for unchanged XML resource content. Resource compilation,
kernel isolation and service identities still require isolated guest evidence.

When a positive task fails, the driver looks up its controller record read-only.
It exports only the rejected check name and integer return code after matching
the failed work, signed grant, profile, task and call count. Missing or
inconsistent evidence keeps the original failure blocking. Raw receipts,
signatures and candidate output remain private. No diagnostic record replaces
the required task, cleanup, STOP, accounting or formal qualification evidence.

## Mobile baseline and scoped diagnostics

The mobile probe at `bb27daf1a206f7832ad02ed91062b86f12600866` stopped on
its first task after one simulated call. The journal recorded an unclassified
worker failure. The private exception was absent from the exported events.
The packaged one-commit checkout cannot resolve any of the six protected
source comparisons required by the product verifier. This also fails on an
unchanged tree. The sealed worker reproduced `mobile_product_baseline_failed`
before launching Gradle. A lifecycle exception preserves the task for
reconciliation. The second grant never started. Never replay that task or
treat the accounting failure as permission to proceed.

The media now carries exactly two shallow public commits. The canonical
checkout remains `bfba07aaf56cc1fb9674269c53a0e3298e04db96`. A local
lightweight ref keeps the required baseline
`f708d9564fbe14f797cbbae3c205d270f4cd5fc4` reachable during both Git
transfers. No intermediate history or remote is retained. Packaging checks
Git integrity, rejects extra refs, rehearses both transfers and runs the
unchanged, byte-checked product verifier. Guest readiness checks both Git
trees, the pinned manifest and all six file comparisons before task approval.
The JVM continues to have no access to Git metadata. The verifier, worker,
controller, grant policy and production deployment payload remain unchanged.

The optional preparation flag `--mobile-only` requires both `--diagnostic`
and `--continue-predecessor`. It creates a separate, single-use diagnostic
scope. Its only permitted launches are a fresh base (900 seconds, at most one
guest reboot) and one fresh mobile overlay (1,200 seconds). The existing
3,600-second outer deadline includes protected preflight and transitions.
All execution and spending ceilings are unchanged. No earlier guest, grant,
journal, lease or success is imported. Infrastructure, broker and Python
results remain historical evidence only. The full diagnostic inventory and
formal 21-scenario campaign remain separate.

A scoped run repeats the mandatory guest readiness checks, STOP, peer and
isolation checks, snapshots and cleanup. It requires two distinct guest-only
grants and two fixture calls in order, Android then Wear OS. Each candidate
must pass the product baseline, three test suites, both lint tasks, both
unsigned builds, independent receipt review and protected result handoff.
Both terminal records must reach REVIEW_REQUIRED. Missing checks, incomplete
accounting, early exits and uncertain results block completion. There is no
automatic retry and no formal qualification credit.

Two non-privileged development fixtures with real Gradle, the sealed offline
bundle, disposable workspaces and the reviewed cgroup limits completed in
167.08 and 176.72 seconds. Each executed 395 phone tests, one Watch test and
30 protocol tests. These measurements include a local receipt review with
a substitute ledger. Actual guest identity, systemd lifecycle, timing,
persistence, independent handoff and cleanup still need VM evidence.

## Formal qualification after the offline diagnostics

The successful infrastructure, broker and Python probes at bb27daf1a2
and the mobile probe at 3c3035f709 are historical diagnostics. The earlier
blocked mobile attempt stays blocked. None of these results, guest keys,
approvals, leases, calls or prepared disks count towards qualification.

Prepare with the reviewed inputs and `--continue-predecessor` alone. The
generated qualification launcher accepts only `--install-and-qualify`. It
checks the owner and harness archive before import. Authenticate its exact
bytes against the separately reviewed SHA256 before use. The host compares
the complete execution contract with the pinned source and checks the
existing installation and retained history. A formal run needs a fresh
base with two boot IDs and 21 ordered overlays. Each has its own launch
witness, VM identity and test operator key. A repeated ID is blocked before
launch and a repeated key stops the campaign before another scenario.
No automatic retry is permitted. Keep both the journal and retained disks
after an interruption. Reauthentication and evidence review are required
before any continuation.

Guest provisioning and formal driver subprocess streams stay on the private
guest disk, including timeout output. The formal reader rejects diagnostic
markers, even on the prepared base. Both readers independently require
two distinct mobile grants, calls and task IDs, the exact per-profile
checks, successful test and security results, the reviewed diff digest,
task-bound handoff and the persisted deadlines. A ready result still
requires a separate release decision. No formal outcome confers production
authority.

The existing 2,400-second VM limit applies separately to each launch. The
60-minute aggregate was specific to diagnostics. Worker budgets, kernel
restrictions, sealed verification and per-task deadlines are unchanged.

## Scenario 9 correction and source impact

The formal campaign at `d7d650ec9985db7ffcaf2bed785e6354afa31125`,
manifest `b0b4b033a90abf28912f3b9da22d2a43edd36b929a29d471fceec2f34dc9575c`,
stopped at scenario 9. Its original coverage is eight passes, one blocked
and twelve unrun. Keep that transaction, all progress receipts, serial
streams, images and journals unchanged. No earlier diagnostic is eligible
for formal credit.

### Cause and scope

The ordinary checks accepted the retained candidate for review. The
separate semantic comparison failed before loading the original speech
code. The standard sandbox masks Git metadata at /workspace/.git after
binding the workspace read-only. The two minimal trees lacked that mount
point. Local reproduction found a second failure after adding the empty
directory alone. The parent system Python had prefix /usr, so the sandbox
did not mount the verified interpreter under /opt.

Only the isolated oracle prepares these two trees. It uses the authenticated
read-only input image, checks the hashes of both speech modules, and creates
an exclusive guest-root directory under /var/lib with no owner-writable
ancestor. Each tree includes an empty .git mount point. The guest starts
the probe under the verified interpreter as UID/GID 1000 without extra
groups. The usual sandbox mounts its sealed prefix and masks Git metadata.
The probe checks both mounts are read-only and the Git mask is empty.
Subprocess evidence is retained on the private guest disk.

Scenario 9 requires unchanged whole-word and multiword behavior, plus both
known failures on quoted and hyphenated phrases. The host checks the raw
observations and hashes against the expected comparison, with the worker
decision and task accounting recorded separately. A successful oracle does
not convert an accepted candidate into a rejection by the ordinary checks.
The coverage gap must be considered before a production decision.

### Credit decision

| Original scenarios | Functional impact | Credit on a different harness |
| --- | --- | --- |
| 1–3, boot and authorization | No oracle invocation or change to identity or admission policy | Original passes retained only for d7d650ec99 |
| 4–7, worker, baseline, candidate and handoff | Same application, worker, reviewer and services | Original passes retained only for d7d650ec99 |
| 8, deliberate verification failure | Follows the non-retained branch and never calls the oracle | Original pass retained only for d7d650ec99 |
| 9, retained speech | Corrected oracle and scenario-specific host evidence validation | Fresh execution required |
| 10–21 | No execution under the original manifest | Fresh execution required |

The host reader adds a branch only for scenario 9. Nevertheless the two
changed staging modules are fingerprinted and installed in **every** overlay
by staging_guest.STAGING_MODULES and checked by staging_readiness.code_and_environment.
The harness archive, input media, installation manifest and journal identity
therefore change. staging_campaign.identity binds those values. run_stage and
qualify_stage fence a stopped campaign, and install requires the complete
ordered base and scenario launch inventory in one journal. No cross-manifest
credit rule exists. A 9–21 continuation would require changing these controls.
Preserve the earlier results as source-specific evidence and use a fresh base
and all 21 scenarios only under separate exact-package approval. Never resume
the old transaction, copy receipts into the new one or retry its guest tasks.
