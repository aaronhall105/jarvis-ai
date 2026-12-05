# Alpha51 UI redesign — acceptance and release preparation

Status: prepared source; no merge, production signing, tag, publication, deployment or installation authorized or performed. PR155 remains draft. This document is an evidence ledger and approval sequence, not a release authorization.

## Source and identity

- Previously reviewed PR155: `1b5a2bf3218cf84c5a8be8a385fd451ee52bc3e6`.
- Its [Jarvis CI](https://github.com/aaronhall105/jarvis-ai/actions/runs/47494934180) and [CodeQL](https://github.com/aaronhall105/jarvis-ai/actions/runs/47494934197) passed.
- Canonical production source checked on 2026-12-05: `8c4ee2e63e8a01194c7611675a3800ca29a4d4bc`, an ancestor of PR155. GitHub reports no merge conflict. No unrelated working-tree changes were present.
- Candidate: **19.0.0-alpha51 / 190530**. Highest published and consumed tag is Alpha50 / 190520; Alpha51 was unused at inspection. Recheck before tagging; never reuse a consumed tag or code.
- Package remains `com.aaron.jarvisvoice`; production signer remains `009fd523f27cf94eb98917e17670804897e6378e5eccf1ce3ead680721691aac`.
- Core API stays **3.7.0**, realtime protocol **2**, and the entire shared Wear protocol and Watch runtime source remain unchanged.
- The existing paired-artifact pipeline requires matching Phone/Wear release metadata, so both build identities advance. This does **not** require installing the unchanged Watch application.
- `bridge/app/version.py` changes only its product release label, as required by the existing release invariants. No backend behavior, configuration, deployment or running service is changed. Release-manifest source provenance is not evidence that the backend has been deployed from that revision.

New preparation changes are limited to release identity/notes and an Updates error-display correction. An update failure previously set a message and immediately overwrote it during refresh. Errors now persist through the existing preferences and hide the failed progress indicator; a native activity regression test covers the failure and subsequent refresh. Package/signer/checksum/version eligibility and installation approval logic are unchanged.

The previous five-source review and its explicit pins remain intact: [review](../reviews/JARVIS_UI_REDESIGN_REVIEW.md), [before/after pin evidence](../reviews/JARVIS_UI_BASELINE_PIN_REVIEW.json). This preparation changes only the baseline's current version name/code, with corresponding strict version expectations in existing tests. Historical storage digests, APK provenance, signing identity, security markers and verifier behavior are retained. Monotonicity tests now also require exceeding Alpha50's 190520.

## Brief and functionality acceptance

All 28 previous previews were reviewed at 320 × 640 dp and 100%/200% fonts. The original review fixed welcome clipping, selected-voice truncation, small touch targets and task-detail header crowding. Navigation, keyboard/system insets, scrolling, disclosure and unsaved settings have automated coverage. See the linked screen review for the individual screen findings. Final candidate previews and tests are regenerated during release preparation.

| Brief requirement / feature | Source and automated evidence | Physical acceptance still required |
| --- | --- | --- |
| Consistent everyday navigation | One labelled Home/Chat/Tasks/Settings system; larger-font navigation and explicit Back tested | Complete ordinary tasks without explanation; Back returns predictably |
| Clear page purpose and actions | Home prioritizes attention; Tasks exposes Improve Jarvis; shared spacing, labels and controls; 28 preview review | Readability and reachability on actual Samsung display |
| Large text, keyboard, touch and scrolling | Native layout/target tests at 100%/200%; shorter chat viewport; IME navigation hiding and inset tests | Real keyboard, gesture/three-button bars, display scaling, landscape and long content |
| Accessibility | Labels, selected/expanded/dirty states; measurable 48 dp targets in changed controls | TalkBack reading/focus order, switch/keyboard access and readable announcements |
| Voice, microphone and cancellation | VoiceService, capture ownership, routing and runtime contracts unchanged; existing tests retained | Speak/listen/interrupt; deny/regrant permission with owner interaction; background and screen-off behavior |
| Wake word and background listening | Wake engine assets, settings/runtime handlers and permission paths retained | Wake detection/rearming, battery restrictions and long idle periods on Samsung |
| Default assistant and side button | Manifests, assistant components, role/overlay handlers unchanged | Current assistant role, side-button invocation, overlay dismissal/return and microphone ownership |
| History, memory and preferences | Storage contracts unchanged; history/delete/undo tests; explicit Save/discard tests | Existing conversations/preferences/account state present after in-place update; memory recall with an approved harmless prompt |
| Home Assistant, rooms/devices/cameras | Projection/permission/freshness contracts and existing action callbacks unchanged | Current household data, stale/offline labels; owner-selected harmless control; camera detail privacy |
| Watch voice and connectivity | Watch runtime and shared wire protocol byte-identical; Phone Wear bridge unchanged; shared tests pass | Existing Watch stays installed; pairing, voice round trip, cancellation/reconnect, Tile/assistant entry |
| Notifications, tasks and accounts | Existing policy, integration flows and data clients retained; settings and task tests | Notification delivery/actions, current tasks, linked accounts; avoid sending/deleting mail or changing real tasks during inspection |
| Developer Mode | Routing, sessions, attachments, approvals, recovery and gateway contracts retained | Session list/history and read-only review; no paid prompt, approval or execution automatically submitted |
| Supervised development | Separate preparation, approval, activation and publication; exact envelopes/diff/cost limits accessible; stale/uncertain/duplicate tests retained | View existing authorized records only; validate wording/navigation without submitting signed approvals |
| Local and remote connectivity | Route selection/auth/token storage unchanged; offline/mock-response tests retained | Local network then owner-controlled remote connectivity; safe unavailable/timeout/reconnect behavior |
| OTA integrity and recovery | Existing update/version/package/signer gates, tests and release workflows retained | Actual installed signer/code/channel, normal download verification and Android install confirmation after approval |

Simpler navigation grants no new authority. It does not create a child authorization mode or replace existing owner/cryptographic approval requirements.

## Read-only environment inspection

Fresh `adb devices -l`, mDNS discovery with both installed ADB paths, and USB inventory found **no available phone or Watch**. Old documentation and the stale ADB-readiness file are historical, not evidence of a current connection. The owner was asked to make the existing paired devices available while preparation continued.

Consequently installed versions/codes, installed signer fingerprints, permissions, actual device OTA channel, paired transport and current operator enrollment are **not verified in this session**. Neither application was launched, stopped, installed, uninstalled, cleared or changed. Do not substitute the published release version for the installed version.

Once connected, the automatic read-only pass will collect only:

- device model, Android/API level, available disk/battery and connection state;
- package/version/code, enabled state, declared/granted permissions and component identity;
- installed APK path, a local copy of the public APK bytes, SHA-256 and certificate verification;
- current assistant role/voice-interaction service, app operations and service/connectivity metadata;
- Phone/Watch protocol and signing compatibility, without changing pairing or keys.

Private settings and Keystore keys must not be extracted. On a non-debuggable production app, the active OTA channel, saved settings and enrolled owner state may require the owner to open the relevant screen. Screenshots must avoid conversation/account details and remain local unless explicitly approved for sharing.

## OTA and signing prerequisites inspected

- Existing Alpha feed is byte-identical to immutable Alpha50's `update-manifest.json`; it points to 190520, minimum SDK 31 and protocol 2.
- Downloaded **published** Alpha50 Phone/Watch APKs match the public manifest hashes and both verify with the expected production certificate. This verifies published artifacts, not the disconnected devices.
- Phone SHA-256: `80884a955346ec06da30c3b5afce7f76e07dbdb7db34d419abca37a29d22011a`.
- Watch SHA-256: `4c5f7528508126d3785e1bc73a234470724403ebb97851950ab44c793b920422`.
- Repository immutable releases are enabled; Alpha50 is immutable. The Alpha channel remains the existing mutable pointer. Alpha51 must affect only the Alpha channel.
- Canonical branch protection enforces the four existing Actions checks and applies to administrators. Force pushes/deletions are disabled. No protection settings were changed.
- Existing private artifact environment requires Aaron's approval, protected branches, and disallows administrator bypass. The configured public encryption certificate is valid through 2027-11-01; SHA-256 `7b50a4c9a1b8007544d661084808350af35a9812f33e38d58503b7ea5a422742`. It is separate from the Android signer. Private decryption-key availability/recovery remains an owner custody check before signing; no private key was read or generated.
- The tag workflow combines production signing, immutable publication and feed promotion. Creating its tag is therefore a release action, not a harmless preparation step. No tag or signing workflow was dispatched.

Authoritative procedures: [existing OTA pipeline](../ANDROID_OTA_RELEASES.md) and [existing approved private signing process](../ANDROID_PRIVATE_SIGNING.md). Their workflows and approval/security code remain unchanged.

## Safest approval sequence

1. Finish the available-device read-only inventory and record current installation identities. Finish final-candidate CI/CodeQL, tests, both lint variants, unsigned builds and compiled APK checks. Missing devices remain an explicit acceptance blocker, not a pass.
2. Request **merge only** for the exact green PR155 head. Explain that this changes reviewed canonical source but neither the running backend nor an installed application. If approved, record the actual squash SHA and rerun/wait for its exact canonical checks; compare its tree with the reviewed PR tree. Never assume the feature SHA is the squash SHA.
3. Request **private production signing only** for that exact canonical SHA/merged PR using the existing environment and recipient fingerprint. Keep canonical fixed until the job finishes. Independently decrypt and verify its exact APK hash, signer, version, non-debuggable state and provenance. Signing approval must not be treated as permission to publish or install.
4. Obtain an explicit installation/test decision for the exact verified Phone artifact if pre-publication hardware acceptance is desired. This uses the existing same-signature in-place Android installation path and does not install debug builds over production. Keep Watch unchanged. Exercise the table above with the owner; do not execute paid/signed development actions. An owner who insists on first installation solely from Updates must instead accept that candidate hardware acceptance happens after approved OTA publication; do not claim it was performed beforehand.
5. Only after the chosen acceptance sequence, request **OTA signing/publication** for the exact canonical SHA and unused `v19.0.0-alpha51` tag. State clearly that the existing workflow rebuilds/signs and publishes both required artifacts and advances the Alpha Phone feed. It does not deploy Core or install either device. A private tested artifact and a rebuilt public artifact must not be assumed byte-identical: compare hashes/provenance and report any difference before installation.
6. Independently verify the published Phone/Watch artifacts, product provenance and byte-identical Alpha feed. Stop on a mismatch; preserve reconciliation evidence and never blindly repeat an uncertain publication. Existing beta/stable pointers must be unchanged.
7. Request the owner's normal Phone update through Jarvis → Settings → Updates: check, download, then Android's explicit install confirmation. Verify current channel first. Repeat before/after preservation and hardware checks. A Watch installation is unnecessary unless the actual installed Watch proves incompatible.

Each step is a separate approval when it changes canonical source, signs, publishes or installs. No standing authorization to perform later steps is implied.

## Data-preserving recovery

Android and Jarvis both reject a lower version code. The retained Alpha50 APK is **not** an installable rollback over Alpha51. Never uninstall, clear data, use a downgrade flag, replace the signing key, or restore an old application database/Keystore backup to work around this.

Recovery must be a separately reviewed same-package, same-production-signer **forward update** containing the necessary known-good correction and a code strictly greater than every installed/published/reserved code. If Alpha51/190530 is the highest at the time, Alpha52/190540 is the next example; it is not reserved or approved here. Recheck before preparing it. Preserve current non-UI/security fixes and storage contracts; never reset the entire repository/backend to an older release.

The candidate changes no storage schema or cryptographic identity. That supports an in-place recovery without intentional data loss, but actual device preservation cannot be certified before physical checks. `allowBackup=false` is retained: do not promise that ADB backup can recover private app data or enrolled Keystore keys.

If Jarvis still opens, deliver the reviewed higher-code repair through the same OTA page. If it cannot open, a separately approved, independently verified higher-code APK can use Android's normal package installer in place; this is recovery using the existing package trust model, not a new updater. Its explicit install permission and owner confirmation remain required.

**No pre-signed immediate recovery APK exists for this candidate.** The existing private signing gate accepts only the current canonical merged source, so an unmerged recovery branch cannot be signed as a shortcut. Recovery would require a reviewed forward-fix PR, canonical CI, separate signing/publication approval and the owner's installation. Do not promise an instant rollback or secretly weaken that restriction. If a pre-staged signed recovery is mandatory before first installation, pause that installation and obtain a separately reviewed canonical/signing sequence first.

Android reference: [version codes and downgrade protection](https://developer.android.com/studio/publish/versioning) and [same-key update signing](https://developer.android.com/studio/publish/app-signing).

## Results and remaining gates

Local preparation passed 379 Phone tests, 1 Wear test and 30 shared-protocol tests (410 total), with no failures or skips. Debug and release lint both report zero errors: Phone 194 warnings versus the original 197; Wear unchanged at 22. No new warning fingerprints or suppressions. [Both-variant comparison](ALPHA51_LINT_COMPARISON.json) records the removed unused icon warning and two warnings eliminated with the error-display correction. Unsigned debug and release builds pass for both components. Gradle reports that the bundled ONNX/Sherpa native libraries cannot be stripped and packages them as supplied; no library or dependency was changed.

The final exact source, CI/CodeQL run links and final unsigned artifact hashes are recorded in PR155 after this preparation commit. Unsigned artifacts are evidence only and cannot establish production signature compatibility. Production signing, decrypted artifact verification, connected-device acceptance, OTA publication and installation remain unperformed and require the approvals above.
