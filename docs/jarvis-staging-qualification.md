# Permanent isolated Jarvis staging and qualification

## Decision and scope

Prepare an on-demand **QEMU/KVM full virtual machine**, with an independent guest
kernel, Guardian, process namespace, accounts and test journals. Production stays
trusted STOPPED. The guest's own Guardian may activate a task only after a real
cryptographic approval from an enrolled **staging-only** owner key through the
existing bounded-grant path. STOP kills guest UID 995 without reaching a host UID.
There is no exception to either Guardian's rules.

This is a preparation design and testable source scaffold, not a qualified VM.
Nothing is installed, booted, activated or merged by these files. PR169 remains
blocked until its source-bound qualification evidence is obtained and reviewed.
The candidate to qualify is `7bc60545058fdfe53cd16a9b4769840768105df0`, including
PR169's 2 MiB verification allowance. Unchanged application source is canonical
`bfba07aaf56cc1fb9674269c53a0e3298e04db96`. Any subsequent candidate change requires
new evidence. The new staging branch is separate from PR169.

## Infrastructure investigation, 10 December 2026

Read-only observations of the actual host:

- Ubuntu 26.04 amd64; Intel i5-7500T, four physical CPU cores, VT-x and `/dev/kvm`.
- Approximately 30.7 GiB RAM, 24.7 GiB available at inspection; 709 GiB disk free.
- Kernel **7.0.0-43-generic**, systemd **259.5-0ubuntu3.4**, AppArmor
  **5.0.0~beta1-0ubuntu7**, bubblewrap **0.11.1-1ubuntu0.3**.
- Python package **3.14.4-1ubuntu0.2**; libc **2.43-2ubuntu2.8**;
  libseccomp **2.6.0-2ubuntu5**. Cgroup v2 has CPU/memory/pids controllers.
- Unprivileged user namespaces enabled; AppArmor user-namespace restrictions
  enabled. The installed bwrap AppArmor profile and optional local overrides
  have been fingerprinted; do not reproduce CI's weaker global sysctl setting.
- QEMU, qemu-img, libvirt, cloud-localds and nspawn are absent. `/dev/kvm` is
  root:kvm 0660; the owner currently has no device access. No permissions changed.
- Python sealed bundle occupies about 137 MiB; mobile bundle about 2.2 GiB.
- Production controller resource/hardening properties exactly match the reviewed
  values. Research service is active; latest rotation observed 19:32:21 UTC on
  10 December, 198 findings, no discovery model calls. Guardian is trusted STOPPED.

The evidence file `staging-preparation/host-inventory-20261210T212036Z.json` under
`~/.local/share/jarvis-release-preparation/alpha52/` records public package versions,
profile hashes, sealed-manifest hashes and read-only service observations. It
contains no token, signing key, database copy or provider credential.

| Option | Assessment |
| --- | --- |
| Direct QEMU/KVM, dedicated service identity | Preferred: small host change, independent kernel, no default network/management daemon, explicit lifecycle |
| Libvirt/KVM | Suitable alternative for several VMs, but adds a root management daemon, extra groups and network configuration that one VM does not require |
| Remote dedicated KVM host | Best separation of CPU contention if available; no such machine/access is currently identified and no service purchase is authorized |
| Container, user namespace or nspawn | Does not provide the independent host kernel/UID boundary required to resolve this failure; not equivalent qualification |
| QEMU software emulation | Not accepted as a security or timing substitute for KVM; no automatic fallback |

Use supported q35/KVM virtualization, an unprivileged emulator and a host memory
ceiling. QEMU's security guidance explicitly distinguishes hardware virtualization
from TCG and calls for accounting for emulator memory growth:
[QEMU security](https://www.qemu.org/docs/master/system/security.html).
Ubuntu describes QEMU/KVM and the additional management layer provided by libvirt:
[Ubuntu QEMU](https://ubuntu.com/server/docs/virtualization-qemu/),
[Ubuntu libvirt](https://ubuntu.com/server/docs/how-to/virtualisation/libvirt/).

## Proposed resources and host changes requiring approval

| Layer | Proposed limit |
| --- | --- |
| VM guest | 8 GiB RAM, 4 vCPUs, no swap, 64 GiB virtual disk |
| Host emulator service | 10 GiB hard RAM ceiling including emulator overhead, zero swap, 400% CPU, 512 host tasks, one VM, no autostart |
| Guest development controller/worker | **Unchanged** 4 GiB, zero swap, 400% CPU, 512 guest tasks |
| Spending simulation | $1 total, $0.25 maximum per improvement, one model call, no refill; real provider expenditure zero |
| Deadlines | 120-second model deadline, 300-second mobile verification allowance, 420-second combined maximum; Python retains its existing shared task deadline |
| Files | 2 MiB verification-only scratch; 1 MiB development operations, generated files and combined patches; descriptor cap 128 |

Guest OS/supporting services need headroom outside the worker's 4 GiB cgroup.
The VM's 8/10 GiB allocations are a proposed infrastructure allocation, not an
increase to implementation authority. The host service's one-hour campaign cap
covers separate scenarios and evidence collection; it does not extend any task's
signed deadline. Stop a campaign if production service health degrades. CPU weight
10 favors production under contention; do not relax task deadlines if that causes
a staging failure. For repeatable timing, record host/guest load and steal time;
use a dedicated host if contention prevents meaningful measurements.

Initial package proposal: `qemu-system-x86`, `qemu-utils`, `cloud-image-utils`,
with no recommended packages. Read-only apt simulation currently resolves **19 new
packages, zero upgrades and zero removals**. QEMU candidate is
`1:10.2.1+ds-1ubuntu3.4`; cloud-image-utils is `0.33-1build1`. Dependencies include
`ubuntu-virt` and `ubuntu-helper-virt-hwe`; their maintainer actions must be reviewed
before the final installation approval. Never run autoremove, an OS upgrade,
reboot, network bridge creation or production unit restart as part of this action.
Package dependency versions and maintainer scripts will be hash-bound in the
installation proposal; drift requires a new review rather than accepting latest.

The host would receive only VM software plus an on-demand dedicated service,
root-owned approved images and a private writable run/evidence directory. No
membership of the owner's account in kvm/libvirt is needed: systemd gives the
VM's separate service identity access to `/dev/kvm`. No host UID 995 process is
used. Service and image provisioning are separate from package installation and
must be approved as concrete reviewed artifacts before activation.

## Reproducible guest and clean inputs

1. Obtain an official Ubuntu 26.04 amd64 image; validate Ubuntu's signed checksum
   manifest against an independently trusted publisher key. Pin the image hash,
   package repository snapshot and every `.deb` hash. Never use a moving `latest`
   image as a qualification identity. No image hash is invented in the contract.
2. Boot the guest with the **actual running production kernel 7.0.0-43**, not the
   installed meta-package's newer 7.0.0-48. Pin systemd 259.5, not apt's current
   259.9 candidate. Hash public kernel configuration, libc/seccomp/bwrap/AppArmor
   inputs and loaded-profile evidence. If matching packages are unavailable,
   block parity rather than upgrading production or silently accepting drift.
3. Build/provision in a disposable image with no production data. Preparation may
   fetch signed packages on the host only after the corresponding approval; test
   boots have no NIC. Freeze and hash the complete resulting base image.
4. Import only reviewed Git objects/source bundles and the explicitly enumerated
   sealed Python/mobile dependency inventories. Re-run their existing inventory
   verifiers after transfer. Python manifest SHA-256 at inspection:
   `25d2181e0fa5bf2c6f37410bb3625588e8402e9215ca449a23a7323396db23c9`;
   mobile manifest:
   `27a22274bd4673c389c47e3efe5c1d7c4027641e54f8c6d05a119057c3de1149`.
   These identify observed inputs, not a substitute for full file verification.
5. Do not clone the host filesystem, home directory, Docker runtime, Android
   signing directory, Git credential config, `.env`, keys, journals or databases.
   Do not use broad tar/copy commands. The failed speech payload, if needed, is a
   reviewed code-only fixture, not its production approval/audit bundle.
6. Provision guest accounts with worker UID:GID **995:980**, owner **1000:1000**,
   and integration UID:GID **994:979**. Keep production path
   names inside the guest where code pins them; identical strings do not imply
   any shared mount. Create empty journals with the real schema constructors.
7. Generate fresh ECDSA owner/test keys inside the guest. Enroll only staging
   public keys, with staging IDs. Record their fingerprints as test identities.
   The normal signature domains/validation remain intact; source, policy hash,
   revocation epoch, request ID and staging key bind each genuine test signature.
   No production key is copied or enrolled and no guest key is enrolled on host.
8. Produce a root-owned guest install manifest from reviewed source bytes and
   fresh guest policy. Validate modes, ownership and hashes with real validators.
   Do not invoke the production upgrade/recovery installers against nonexistent
   historical installations or invent predecessor/reconciliation receipts.

A clean guest provisioner is still required. The existing production installer's
`host_policy()` consults live GitHub, Docker/Core identity and production mount
metadata; blindly invoking it in an offline VM would fail. The staging provisioner
must explicitly derive its fresh policy from immutable local source/image inputs,
record that bootstrap difference, and retain the real runtime policy validation.
Protected upgrade testing starts from genuine installations made inside earlier
staging images, never fabricated production history.

## Same lifecycle, explicitly bounded substitutions

Reuse the existing operator broker, status socket, admission broker, controller,
Guardian task leases, worker subprocess, sealed verifier, independent reviewer
and result-publication handoff. Use the same unit files and reviewed mobile
resource override. Exercise actual UNIX sockets and SO_PEERCRED, not direct mocked
callbacks. Trusted readiness and source snapshot creation run normally.

The guest's owner-side fixture driver signs a real bounded offer, submits it
through the gateway, and observes the real queue. The protected coordinator alone
claims the task, activates a matching lease, drops UID/GID and supplementary
groups, and starts the worker. The staging Guardian returns to STOPPED on success,
failure, cancellation and recovery. This is the missing architectural boundary
from the two failed production-host qualification attempts.

The offline substitute is the **only model boundary substitution**. Production
worker construction filters its environment and does not pass arbitrary model
URLs. Do not enable network access, patch the sealed SDK, disable certificate
verification or add a production `TEST_MODE`/endpoint switch to work around that.

Prepare a separate, root-owned **guest-only entry wrapper** with a measured hash
and explicit allowlisted difference from the production entry. Only for the
`development-worker` role after UID validation, it supplies `OfflineFixture` at
`BoundedDevelopmentWorker`'s existing provider-call seam, then delegates to the
unchanged runtime. Guardian, approval, readiness, admission, spending, deadlines,
review and result-handling functions must not be patched. Guest policy pins this
wrapper as staging source, never labels it byte-identical production payload.
The wrapper must refuse a missing/mismatched root-owned run manifest and expected
VM identity. DMI identification is an accident-prevention check, not an authority
or cryptographic attestation by itself.

Each fixture is root-controlled, hash-pinned and bound to the exact deterministic
prompt/model, source task and expected input files. It returns predetermined
structured edits and token counts, or a specified rejection/timeout. Unknown
requests fail closed. No API key is needed; no network or paid provider fallback
exists. Fixture signatures are genuine **test** approvals, never production owner
actions. Staging ledger charges are clearly labelled **simulated**, while actual
external expenditure is independently zero. The existing durable ledger enforces
restart/duplicate call protection; an in-process fixture counter alone is not
claimed to do so.

The prepared `OfflineFixture` source and local worker tests exercise this seam,
including genuine pytest rejection and independent receipt verification. The
wrapper, guest provisioner and process-level scenario driver are not yet complete
or installed; the contract explicitly lists them as unprepared assets.

For result handling, use the real protected local handoff and journal. GitHub
publication, signing, merging, OTA and deployment have no credentials or network
route. Validate refusal without separate release authority. A private local Git
fixture may test integration mechanics, but must not be reported as a published
PR. Future backend/upgrade campaigns may add guest-only Core/Docker services from
reviewed images with synthetic data; never substitute a fake healthy response for
an acceptance check on a component claimed to be qualified.

## Isolation, evidence and reuse

QEMU has no NIC, user networking, port forwarding, shared folder, virtiofs/9p,
clipboard, guest-agent channel, SSH-agent forwarding, host disk/USB passthrough
or host Docker socket. The `.service.example` uses a separate unprivileged
identity, KVM, q35, a device allowlist and restrictive host service properties.
It is a review template, not an executable installation procedure; emulator
compatibility and actual disk-chain checks remain mandatory before first use.

Use one immutable, root-owned base image and a new bounded qcow2 overlay per run.
Validate the entire backing chain against approved paths/formats/hashes before
starting the unprivileged emulator. No caller-supplied QEMU arguments or external
backing paths. A fixed-input read-only medium supplies source/manifests; copy files
inside the guest. Export evidence over a private serial socket using bounded,
length-delimited data. Never mount a guest-controlled filesystem on the host or
execute guest output. A host collector must record the service exit/signal/OOM,
timeouts and partial logs even when the guest cannot write a final report.

Collect process identity, real cgroup effective limits, NNP/capability/seccomp,
AppArmor label, namespace identity, source/environment hashes, all mandatory
commands/results/test counts, real signatures and admission results, ledger
reservations/charges, revocation generations and independent review receipts.
Read timing from monotonic clocks around the genuine complete lifecycle.
A missing stage is NOT_RUN, never PASS. Root/owner collection is independent of
candidate writable directories. Seal a final artifact inventory and an owner-readable
report on the host, retaining full private details and all failure evidence.
Host hashing proves retained bytes, not remote attestation of arbitrary guest claims.

A fresh run has a fresh test realm and fresh test budget, clearly separate from
prior runs. Within a run, no budget refill, journal deletion or reset is allowed.
Restart/upgrade tests reuse that run's journals and keys. Archive evidence before
creating another overlay; failed runs are not automatically deleted. Inventory
and retention caps must block new runs rather than silently purge failures.

## Qualification matrix

All 21 scenario IDs are in the generated contract. Required observations include:

| Scenario group | Required acceptance evidence |
| --- | --- |
| Idle / STOP | Trusted guest STOPPED; unsolicited UID 995 worker and descendants terminated; no grant/call effect |
| Authorization | Unsigned, wrong key, changed scope/source/policy, replay and another staging realm denied; genuine staging signature accepted once |
| Runtime parity | Actual 995:980, empty supplementary groups, sealed executable, all effective cgroup/syscall/AppArmor/namespace restrictions match |
| Unchanged source | Exact canonical tree passes mandatory tests, Ruff, format, Bandit, compilation and independent source/coverage review |
| Passing candidate | Fixture generates bounded real edits; actual tests and independent review run; result reaches protected prepared-result state |
| Defective candidate | Unchanged tests reject a deliberately wrong edit; no successful result receipt; another approved improvement can continue |
| Retained speech change | Code-only offline replay; quoted/hyphen semantic regressions rejected in addition to all mandatory checks |
| STOP / revocation | Mid-call and mid-verification STOP kills descendants, revokes generation, blocks stale approvals, preserves reservations and evidence |
| Restart | Kill coordinator/worker at defined transaction points; no second call, uncertain outcomes remain blocked, genuine recovery preserves journals |
| Accounting | Zero external spend; measured simulated token arithmetic, reservation preservation, per-task/total ceilings, duplicate refusal and no refill |
| Limits / timing | 1/2 MiB boundary probes, FD 128, all memory/swap/CPU/pids controls; whole Python task within its existing deadline; mobile within 120/300/420 bounds |
| Independent review | Altered source, receipts, hashes, missing tests and dishonest success flags denied outside the generated-code process |
| Multiple offers / research | Multiple genuine staging offers; blocked/failed/active work does not stop scheduled research or unrelated discovery |
| Progress / results | Ordered stage events reflect journal state; failure reason and simulated cost accurate; no fabricated progress; raw details optional |
| Android / Watch | Existing sealed mobile tests/lint/unsigned builds/product baseline/independent verification; unchanged components not released |
| Final state | Guest Guardian STOPPED, no worker descendants, immutable evidence; production health unchanged throughout |

Run unchanged source and negative controls before any passing-candidate claim.
Then run the genuine complete task path with a deterministic fast model, controlled
latency, and timeout scenarios. The previous separately timed ~44-second baseline
and ~44-second candidate runs do not demonstrate the Python task's shared deadline.
Do not extend it, skip baseline tests or exclude setup time to obtain PASS.
Offline timing proves the bounded implementation path, not real-provider latency
or model quality; these limits must appear in the final evidence summary.

App evidence includes gateway responses and existing Android presenter/rendering
checks for Researching, Available improvements, In progress and Results. This
preparation does not install an app or claim physical-device verification. Log
missing understandable explanations/live progress as product gaps, never label
raw JSON as satisfying that requirement.

## Implementation and approval sequence

1. **Complete now:** source contract, read-only host inventory, infrastructure
   comparison, offline fixture implementation, negative/worker integration tests,
   unit review template and this acceptance plan. Preserve PR169 unmerged.
2. **Prepare before installation approval:** verify package maintainer actions and
   hashes; acquire/pin official image metadata; finish safe guest provisioner,
   staging-only wrapper, owner driver, bounded evidence collector and image-chain
   validator. Test their negative cases locally/CI. Provide an exact file/action
   inventory and a source commit; no broad privileged launcher with unresolved
   placeholders is acceptable.
3. **One explicit infrastructure approval:** install the reviewed VM packages and
   reviewed staging infrastructure only. No production Guardian/broker/backend
   update, reboot, host network change, key/account alteration or paid task.
   Package/service changes have an owner-reviewed rollback inventory. An initial
   VM boot may run only once all artifact/identity/network gates pass.
4. **Guest provisioning and qualification:** after that scope is approved, build
   the pinned guest, verify parity, run every scenario, preserve failures and
   correct confirmed guest/preparation defects. Do not mask parity failures with
   simulation. Record actual emulator hardening behavior and performance.
5. **Review evidence:** provide source/image/fixture/config digests, every stage,
   deadline and accounting result, allowed-difference manifest and remaining
   limitations. Obtain review before PR169 merge; installation of its production
   correction remains a distinct later approval.

No administrator authentication is needed for the current preparation. The
existing activation, failed task, production budgets and history are untouched.

## Preparation validation

Local full regression: **3,586 passed, 14 existing skips, 170 passing subtests**
in 181.86 seconds. Focused staging/bounded-experience/HTTP/Guardian-lease/provider
suite: **53 passed**. The 22 new tests cover strict fixture binding, token/file/time
bounds, duplicate-call refusal, deterministic timeout, real worker acceptance and
rejection, independent receipt tampering, unchanged tests and simulated accounting.
Ruff correctness/format, high-severity Bandit and the unchanged product baseline
passed. Existing Starlette/httpx deprecation warning remains.

These are source/local integration tests. No QEMU service, VM, guest provisioner,
guest signature or production task was executed by this preparation. Every guest
qualification scenario and required unprepared asset remains explicitly pending.
