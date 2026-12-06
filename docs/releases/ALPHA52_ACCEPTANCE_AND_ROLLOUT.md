# Alpha52 continuous improvements: release and protected rollout

Prepared for owner review on 2026-12-06. This is not activation, deployment,
production signing, publication or installation authority.

## Reviewed source and release identity

PR160's approved head was `dea8e523dcf36ca779181d16303d0de924b54f1d`.
GitHub merged it as `03ea9917eaa8635537b4e3b36023b0122d2d79e0`. Both trees are
`61341711d47c3f63be51de11b5add8274afb972c`: there are no file differences.
Canonical CI run: [47633490477](https://github.com/aaronhall105/jarvis-ai/actions/runs/47633490477).
Canonical CodeQL run: [47633490460](https://github.com/aaronhall105/jarvis-ai/actions/runs/47633490460).
The source-bound phone/Watch qualification is repeated on that actual merge;
its report identities and final results are recorded in the release-preparation PR.

Alpha51 / 190530 is already published. Alpha52 / 190540 is the next unused
identity under the existing +10 convention; its remote tag was absent at review.
Recheck current canonical, tags and release/feed state before signing/publication.
This branch updates synchronized phone/Watch/product metadata and exact-version
test expectations only. The baseline manifest changes only its two current-release
identity values. Historical hashes, protected screens, assertions, signer, package,
Core API 3.7.0 and realtime protocol 2 are unchanged. No baseline is regenerated.

Watch runtime and the shared protocol are byte-identical to Alpha51. Both release
identities advance because the existing pipeline requires paired artifacts; the
Watch does not need installation for this phone feature. No updater is added.

## Read-only host inventory and preparation boundaries

At inspection the protected Guardian was STOPPED, state schema v1. The installed
broker bundle was `84b2bd7c00e5d1211eec9a00db5963adca0cb2c220e59ea260c0ec5567c71de2`.
Neither `bounded_improvements`, `bounded_tasks` nor either mobile policy was set.
The controller was inactive with 512 MiB RAM, one CPU and 32 tasks; no controller
timer was enabled. The sealed mobile production path was absent. The existing
sealed Python worker environment was present and is retained, subject to its
normal integrity check. No protected provider file or credential was modified.

The local canonical checkout remained clean at
`8c4ee2e63e8a01194c7611675a3800ca29a4d4bc`; GitHub canonical has advanced. Do not
confuse a repository merge with a host deployment, or silently move that checkout
while preparing a release. The exact final canonical checkout, source snapshot,
protected payload and qualification must be reconciled during approved rollout.
Existing running Core, data mounts, settings, accounts and devices are untouched.

## Staged rollout, one approval at a time

1. **Release-source merge only.** Review this metadata/rollout PR, require green
   CI and CodeQL, and approve its exact head. Compare the resulting canonical tree
   and repeat canonical checks and source-bound mobile qualification. Never reuse
   the earlier qualification for a different commit, even if only metadata changed.
2. **Inactive protected infrastructure staging.** With separate exact-source owner
   approval, prove trusted STOPPED and process quiescence, preserve existing audited
   state and private configuration, reconcile the clean canonical checkout and
   source snapshots, then use the reviewed upgrade path. Destination bundle:
   `59b5f3a6e07387a3335e4ae967f3c078dbb7330a48f8ddf7900e2b5c86347f88` (48 files).
   Retain all existing operator keys, policies, ledgers and private provider files.
   Provision the sealed mobile bundle at `/opt/jarvis-supervised-mobile-v1` with
   root ownership and immutable inventory checks; do not install the user-owned
   test replica as though it already had production trust. Verify the existing
   Python environment against its unchanged lock. Keep bounded execution policies
   absent and retry timer disabled. Validate installed hashes and retained STOPPED.
3. **Read-only discovery/interface rollout.** Separately approve the narrow gateway
   and required API rollout; preserve the working Core and all existing mounts and
   services. The existing gateway uses `JARVIS_AUTONOMY_OBSERVER_ENABLED=true` and
   `JARVIS_CONTINUOUS_REVIEW_ENABLED=true`, its existing authoritative source and
   durable observer journal. Do not create a competing daemon or copy live databases
   into worktrees. Six-hour review cycles rotate across all ten areas; each scans
   at most 24 files / 4 MiB and produces at most 32 findings, caching Git blobs.
   No model call is required. Keep pending/failed/active work independent from
   discovery and show unsupported findings as hypotheses, not executable offers.
4. **Bounded execution and mobile resources.** Requires separate explicit authority
   approval; see the exact scope below. Migrate Guardian task leases only with
   trusted STOPPED and confirmed quiescence. Retain all previous spend/reservations.
   A genuine app approval then authorizes only its displayed task and local result.
   Validate idle/read-only status before enabling the five-minute retry timer on
   the existing controller. No automatic approval or sample paid job is allowed.
5. **Phone signing and OTA.** Once the required source and host compatibility are
   verified, request private production signing for the exact canonical SHA and
   merged release PR through the existing encrypted artifact/owner-review workflow.
   Verify decrypted APK certificate, package, version, non-debuggable status and
   checksums. Request OTA publication separately. Its existing tag workflow signs
   and publishes the paired artifacts and advances Alpha; creating a tag is itself
   a protected release action. Verify published bytes against the private artifacts,
   manifests, checksums and feeds; preserve beta/stable. Neither workflow installs
   a device or deploys the backend. The owner then uses Jarvis Settings → Updates.

The sequence is preparation, not permission to perform the next step. App delivery
can be staged independently, but must truthfully show unavailable host capabilities
until their separate rollout is complete. Do not promise a working live queue from
an app-only update.

## Proposed mobile allowance and resource change

Only the existing `jarvis-autonomy-broker-development-controller.service` receives
its reviewed `systemd/autonomy/mobile-verification.conf.example` override:

| Limit | Proposed value |
| --- | --- |
| Verification-only allowance | 300 seconds, mobile v2 signed grants only |
| Model-call window | Existing maximum 120 seconds, unchanged |
| Total task lease | At most 420 seconds, also capped by original grant expiry |
| RAM / swap | 4 GiB / zero |
| CPU / process count | 400% / 512 tasks |

Broker `bounded_improvements.mobile_verification_seconds=300` and Guardian
`mobile_verification_seconds=300` are both required. Guardian `bounded_tasks` and
broker bounded-improvement provisioning are separate authority changes, not a
side effect of installation. Preserve the existing configured provider/model,
call/token limits and verified prices. The reviewed hard ceilings remain four
calls, 32768 input / 8192 output tokens and $1; these are ceilings, not a request
to raise existing lower limits or permission to spend. The aggregate budget must
be explicitly reviewed without resetting or forgiving past reservations. No
unlimited timer, generic RESUME, new signing identity or extra edit path is granted.

Readiness checks actual kernel limits, exact qualified source, the immutable tool
inventory and all mandatory check receipts before spending. Both mobile profiles
must pass with at least 30 seconds of allowance headroom. Changing source requires
new evidence. Emergency STOP, revocation, expiry, independent review and separate
result publication remain authoritative. Approval of resources alone authorizes
no model call; each implementation still requires the enrolled owner's signature.

## Acceptance and data preservation

Automated gates: all Python and Android regressions; both phone/Watch lint and
unsigned builds; product/security baseline; installer/rollback integrity; CI and
CodeQL; exact-source mobile qualification for each profile; duplicate grants,
multiple queued items, independent research, failed checks, interrupted tasks,
spend conservation, restart recovery, STOP and protected draft-result handoff.
Results prepared locally must never be described as released benefits.

After separately approved rollout/installation, check the real phone with owner
interaction: local and remote connectivity; conversations/history/preferences;
microphone, wake word/background listening; default assistant/side-button overlay;
Home Assistant rooms/devices/cameras; notifications/tasks/accounts; existing Watch
voice/connectivity; Developer Mode; all four improvement views; small screen,
large text, scrolling, keyboard, TalkBack and touch targets. Ordinary browsing
must not sign or spend. A real paid test needs its own bounded owner approval.
Do not enroll a replacement key, auto-approve, or claim hardware/provider results
from deterministic fixtures.

## Recovery

For a host rollout failure, retain STOPPED, terminate/reap only the supervised
worker, preserve uncertain spend and audit records, and use the reviewed broker
upgrade transaction recovery. Never blindly replay an interrupted request, restore
old ledgers over new evidence, revoke unrelated keys, or restart the working Core
as a generic remedy. Restore service configuration only to its recorded reviewed
state; unknown partial upgrades require reconciliation before retry.

Android rejects lower version codes. Retaining Alpha51 is useful evidence, not
an installable downgrade over Alpha52. A repair must be a separately approved,
same-package/same-production-signer forward update above every consumed code
(Alpha53 / 190550 if still next at that time). Never uninstall, clear app data,
replace keys or use downgrade flags. Keep current storage/security fixes. No
pre-signed recovery APK is claimed. If Jarvis opens, use its existing Updates page;
otherwise any in-place higher-code recovery installation needs separate approval.
