# Current validation status

This document records validation categories for the unified Jarvis product. It
does not replace CI logs, signed release manifests, runtime health, or physical
device evidence.

## Production check on 27 December 2026

The following results cover [commit c4c8591](https://github.com/aaronhall105/jarvis-ai/commit/c4c8591bd25ab506702e950e5b58f5caa8481bc0).
Check the [current source](README.md) and the [Actions history](https://github.com/aaronhall105/jarvis-ai/actions)
when evaluating a later revision.

| Scope | Evidence | Limit |
| --- | --- | --- |
| PR #175 | [Jarvis CI](https://github.com/aaronhall105/jarvis-ai/actions/runs/52167740073) and [CodeQL](https://github.com/aaronhall105/jarvis-ai/actions/runs/52167740074) passed on the PR head | A separate run on the squash commit was unconfirmed |
| Offline Core image | Import, syntax, routing, simulated search health and isolated memory tests passed | No live provider or physical device was needed |
| Operator-reported Ubuntu deployment | All 87 selected module checksums matched the intended build with local overrides. Both readiness checks returned HTTP 200, including integrations, Home Assistant and storage | One installation. Individual devices and all optional accounts were not tested |
| Recovery | An earlier startup user mismatch triggered rollback. The previous Core passed readiness. The corrected deployment then passed | Mounted data stayed in place. Database restore was not tested |

### What to check next on a deployment

Test a two-turn conversation, a real search with sources and an authorised
home read. Live calls can incur charges. Check audio, interruption, updates
and conversation continuity on physical devices before claiming device support
has been verified for a build.

### Documentation checks

Run `python3 tools/tests/test_current_documentation.py` for README links and
version consistency. Run `python3 tools/verify_product_baseline.py --skip-ref`
to compare the baseline with the product. Jarvis CI runs both through the
tools test suite and baseline step.

---

## Historical evidence — earlier candidates only

The sections below preserve earlier reports as written. Their dates, pending
items and release labels apply to those older builds.

### Phase 1 candidate (historical)

The alpha40/190420 candidate adds an Android dashboard, disabled-by-default
observe-only API and protected autonomy tooling. Current local results and exact
certification gaps are in [the Phase 1 matrix](docs/autonomy-phase1-certification.md).
Passing local checks does not authorize merge/signing/install or certify a phone.
Guardian remains STOPPED; no autonomous engineering is enabled. The following
sections retain historical alpha39 and earlier validation, not current integration
availability or proof for this candidate.

### Previously validated source and release

- Historical release candidate: `v19.0.0-alpha39`
- Release source: the immutable tag, product manifest, and OTA manifest must
  record the exact approved `jarvis/unified-production` revision
- Authoritative branch: `jarvis/unified-production`
- Core application version: `3.7.0`
- Realtime protocol: `2`
- Android Phone and Wear versionCode: `190410`

The tag-triggered workflow fails closed unless the tag equals the current
authoritative branch head. It builds Phone and Watch from that one revision,
verifies package/version/signing identity and compiled product markers, and
generates checksums, inspection reports, a product manifest, and OTA metadata
from the exact published bytes.

### Core and repository checks

The alpha39 release candidate adds deterministic durable room occupancy to the
Core-owned HomeExperience projection,
authenticated Home API, Android Home/room/detail UI, read-only offline cache,
and a Home Assistant presentation bridge/dashboard. It retains alpha36
physical-device/proactive behavior, alpha35 whole-home grounding and verified
set actions, plus alpha34's shared Android shell, focused composer, endpoint
failover, and realtime voice.
Its complete test and release-gate evidence is recorded in the release PR and
immutable OTA workflow run rather than inferred here.

The protected release PR and post-merge alpha39 head must repeat the applicable
checks before the immutable release tag is created.

### Google Personal Integrations v1

Controlled live validation established:

- Google identity, Gmail, Calendar, and Contacts were connected and healthy;
  Microsoft remained truthfully Setup Required.
- Gmail inbox/read/thread, unread, sender, and subject searches returned real
  provider evidence.
- Gmail draft and reply-draft readback passed without being reported as sent.
- One explicitly approved self-addressed test email was sent exactly once and
  produced one verified send receipt. No external recipient was used.
- Calendar timezone, date-range, free/busy, temporary create, update, and
  cancel passed provider readback; the temporary event was removed.
- One durable Gmail monitor survived Core restart, completed exactly once,
  produced one verified completion receipt, and appended one assistant result
  to its originating conversation. Later worker cycles produced no duplicate.
- Encrypted credentials survived restart and all four Google providers remained
  connected and healthy.

Live Contacts provider health and no-result behavior passed. The connected
account did not contain suitable test contacts to prove both unique and
ambiguous-name resolution live. Automated tests cover both paths and fail
closed without inventing addresses.

### Android Phone and Wear OS

The alpha38 source retains the approved Phone/Watch lineage, shared protocol,
Integrations activity and OAuth deep link, Developer capability,
delete-current-chat, realtime recovery, assistant/overlay/wake support, Wear
bridge, Tile, voice, and current branding. The Android connected-provider
parser now renders null/missing/blank detail as no detail rather than the
literal text `null`; tests cover both empty detail and verified account email.

Alpha36 keeps first-class Chat/Tasks navigation, shared Core routing, offline
cached task state, and a generic bounded/continuous progress renderer. Package, version, versionCode,
production signature, resources, manifest, and compiled markers are verified
again from the final signed alpha38 APKs during publication.

### Persistence and runtime

The unified deployment workflow performs read-only SQLite integrity checks
before and after Core replacement. Google live validation preserved persistent
mounts and all Core/speaker stores passed `PRAGMA quick_check`. Conversations,
messages, memory, durable jobs, receipts, integration accounts, OAuth sessions,
and encrypted credentials remained intact.

Core and Developer report the deployed source revision. If exact alpha38
provenance requires redeployment after the release-only merge, the guarded
deployment path must preserve those stores and recheck provider health.

### Physical validation status

The alpha26 Phone completed an earlier in-place OTA with data preservation and
serves as the physical rollback baseline. Publishing alpha28 does not by itself
prove an alpha28 install.

- Phone alpha38: pending in-place user OTA validation.
- Watch alpha38: pending in-place user validation.

Neither application should be uninstalled or have its data cleared during
validation.
