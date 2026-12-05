# Jarvis UI redesign — source review

This change implements the redesign brief in the existing Android application. It is not a release or installation authorization. The source branch is `design/simple-ui`; its starting point and the canonical remote head verified on 2026-12-05 are `8c4ee2e63e8a01194c7611675a3800ca29a4d4bc` (PR154).

**Release-preparation follow-up:** this document records the initial UI review at `1b5a2bf`. The Alpha51 candidate adds version metadata and an Updates error-display fix; current test/lint totals and remaining physical acceptance gates are in [the Alpha51 release plan](../releases/ALPHA51_ACCEPTANCE_AND_RELEASE.md).

## What changed

- **Improve Jarvis:** latest request, friendly state and next valid action; deliberate disclosures for recovery, setup, complete envelopes, proposal diff, checks and receipts. Material costs, provider-call limits and execution time remain outside disclosures before preparation or development approval. Preparation, approval, activation and publication remain separate confirmations. Unconfirmed request submission offers read-only status recovery, not resubmission. Running/review states cannot offer an old approval; confirmation handlers also reject duplicate taps or a replaced task.
- **Primary screens:** one labelled Home/Chat/Tasks/Settings navigation bar; it moves to two rows at large font sizes and hides for the Chat/Settings keyboard. Chat's conversation menu retains clear-chat confirmation and the existing Developer session actions. Tasks exposes Improve Jarvis and uses Needs you/In progress/Scheduled/Finished labels with the existing filter identifiers. The whole task body scrolls so large text does not leave task details in a tiny viewport. Home retains its data and controls, with attention items before other sections when present.
- **Settings:** shared controls, persistent Save, explicit unsaved state, and keep-editing/discard navigation decisions. AndroidX's existing back dispatcher handles system Back. Existing saving, permissions, wake-word, voice, connection, account, developer and diagnostics actions remain.
- **Secondary screens:** shared colours, button styling, larger targets and scalable headers in history, activity, accounts and past improvements; bottom navigation retained in Home/room details; task details and updates receive system-inset handling. Update verification, download and installation handlers are unchanged.

## Protected behaviour and source review

No changes to package/version identity, manifests, permissions, launcher/default-assistant intents, production signing configuration, Android Keystore implementation, stored-data formats, server APIs, release workflows, worker scope, Guardian/broker/Gateway policy or credentials. No modification of PR153 or candidate 90 history.

The following source files are byte-identical to the starting commit: `AutonomyClient`, `AutonomyControl`, `AutonomyPresentation`, `DevelopmentProposal`, `DevelopmentRequestStore`, `SecureStore`, `VoiceService`, and `DeveloperClient`. All Wear and wearprotocol production sources are unchanged. Original request identity, expiry, signatures, evidence validation and publication-receipt predicates remain in those existing implementations.

The first CI run correctly rejected five protected source differences. Each was reviewed individually against `8c4ee2e` before updating its pin. The original checkout passes the unmodified baseline verifier. The review below covers the final source, including the visual-review corrections:

| Pinned source | Exact scope requiring baseline review | Preservation evidence |
| --- | --- | --- |
| `MainActivity.java` (digest) | Bottom navigation attachment/IME insets, 56 dp mic target, blue send action, scrollable large-font welcome | Existing composer, voice-entry, keyboard, routing and session tests pass; actual handlers unchanged |
| `SettingsActivity.java` (digest) | Shared styling, Save/status placement, in-memory dirty comparison, labelled controls, multiline selected values, 48 dp switches and back/navigation protection | Save implementation retained; existing integrations and settings assertions plus unsaved-navigation/back tests pass |
| `ImprovementsActivity.java` (digest) | Shared tokens/buttons, scalable targets and large-font header | Request/approval/deploy/archive/restore handlers unchanged |
| `ChatHistoryActivity.java` (exact source) | Shared tokens, buttons, 48 dp back/menu/search targets, menu icon and large-font header | Existing chat-history deletion tests pass; history/data handlers unchanged |
| `ProactiveActivity.java` (exact source) | Shared tokens/buttons, 48 dp switches/checkboxes/importance slider, labelled slider and large-font header | Settings, notification and event handlers unchanged; existing proactive policy tests pass |

### Individual preservation findings

1. **MainActivity:** only `buildContent`, `buildComposer` and `applySystemInsets` change. Sending/cancellation, microphone routing and permissions, mode switching, shell intents, attachments, stored history, Developer sessions/approval and both destructive confirmations are unchanged. The shared shell still invokes those original handlers. Native layout tests reproduce and prevent the large-font welcome clipping introduced by the reduced conversation viewport.
2. **SettingsActivity:** `saveSettings`, `applySavedRuntimeSettings`, `updateWakeControls`, permission/assistant settings routes and chat clearing remain byte-identical method bodies. The new change watcher preserves the original dedicated-wake listener's `updateWakeControls` call. It compares form values only in memory; it neither saves credentials nor logs them. Loading establishes the clean snapshot only after populating the original fields. Back and destination changes require a discard decision for dirty fields; existing Save validation/storage/runtime updates remain explicit. Spinner wrapping changes rendering only, retaining the same options and selection indexes.
3. **ImprovementsActivity:** changes are limited to tokens, button factories, dimensions and header layout. The callbacks embedded in candidate/review cards, API requests, authorization, archive/restore and deployment confirmations are unchanged. No action is newly authorized by the styling.
4. **ChatHistoryActivity:** changes are limited to tokens, header/button/search dimensions and the options icon. Search filtering, selection/opening, new-chat intent, rename, deletion confirmation, trash and undo/restore logic are unchanged. The search field now also meets the 48 dp minimum.
5. **ProactiveActivity:** changes are limited to tokens, dimensions, header layout and accessibility labels. Switch, category and importance values, save/load payloads, event actions, notification policy and all listeners are unchanged. The slider uses an explicit 48 dp layout height because Android's progress widget did not honor View's minimum-height property in the native measurement test.

### Reviewed baseline update

Only the three screen SHA-256 values and the `release_assertions.exact_source.commit` reference change. The exact-source file list is retained in full. The latter reference points to the committed, reviewed UI source, not to a new installed APK. `ground_truth_apks`, installed artifact hashes/source provenance, release version, production signer identity, branding hashes, required/forbidden markers, product-area inventory, verifier implementation/tests and CI/release workflows remain unchanged.

The four Wear/protocol files sharing that exact-source reference were compared byte-for-byte with both the original pinned commit `1eb4c5913a3e69213ec45ad726bebb45779e3c01` and the new source commit. All four are identical; advancing the reference preserves their exact checks. No pin was removed, generalized or changed to a marker check. The explicit before/after values are in [the pin review](JARVIS_UI_BASELINE_PIN_REVIEW.json).

## Validation

- Phone: **378 tests passed**.
- Wear: **1 test passed**; shared Watch protocol: **30 tests passed**.
- Phone and Wear Android lint: **0 errors**, 196 and 22 warnings respectively. No lint suppression or lint baseline was added.
- Phone and Wear debug builds: successful, **unsigned**. `apksigner verify` rejects both unsigned outputs; no certificate/signature was added. No APK is committed or published.
- Existing `DevelopmentProductUiTest` and `AutonomyInteractionUiTest` retain their guard/identity assertions; only intended display expectations were updated. New coverage checks disclosures, complete selectable envelope/diff access, prominent limits, unknown states, in-progress approval suppression and duplicate confirmation protection.
- Existing Home/Chat/Tasks/Settings regression suites pass, including `PremiumShellAndInputTest`, `GroundTruthPhoneExperienceTest`, `HomeExperienceUiTest` and `IntegrationsSettingsUiTest`. Added coverage checks one navigation system, 48 dp targets, 320 dp layouts, 200% fonts, IME/system insets, recovery routing and unsaved settings.
- `git diff --check`: passed.
- Product-baseline command and all seven existing baseline tests: **passed after the individual source review and targeted pin update**. Local baseline tests used Python's standard-library runner; GitHub CI runs the original pytest suite. The verifier and its tests were not changed.

Build tools and dependencies already cached on this machine were used offline. Wake assets were prepared from existing cached files. Signing environment variables were removed for the build and an external, uncommitted Gradle init script set every Android build type's `signingConfig` to `null`:

```groovy
allprojects {
    afterEvaluate { project ->
        if (project.plugins.hasPlugin('com.android.application')) {
            project.android.buildTypes.all { signingConfig = null }
        }
    }
}
```

From `android/jarvis-voice-client`, with the existing SDK configured and that init script available:

```sh
env -u JARVIS_SIGNING_STORE_FILE -u JARVIS_SIGNING_STORE_PASSWORD \
  -u JARVIS_SIGNING_KEY_ALIAS -u JARVIS_SIGNING_KEY_PASSWORD \
  ./gradlew --offline --no-daemon -I /tmp/jarvis-ui-unsigned.gradle \
  :wearprotocol:test :app:testDebugUnitTest :app:lintDebug :app:assembleDebug \
  :wear:testDebugUnitTest :wear:lintDebug :wear:assembleDebug
```

### Lint comparison with the original application

The original `8c4ee2e` Phone and Wear sources were built in a separate detached temporary worktree using the same cached toolchain and offline `lintDebug` tasks. Neither checkout added lint suppressions. Comparison uses a multiset of issue ID, message, project-relative file and source line, ignoring shifted line numbers and checkout roots.

| Module | Original warnings | Redesign warnings | New warnings | Errors in either |
| --- | ---: | ---: | ---: | ---: |
| Phone | 197 | 196 | 0 | 0 |
| Wear | 22 | 22 | 0 | 0 |

The only removed warning is `UnusedResources` for `R.drawable.ic_more`, now used by chat history. Every remaining warning matches an original warning. See [comparison evidence](JARVIS_UI_LINT_COMPARISON.json).

## Screen previews

These are native Android views rendered by Robolectric at API 35, 320 × 640 dp, with 100% and 200% font scales and simulated system insets. They use test fixtures or empty/offline states. **They are not device screenshots or evidence of a live service, installed update or completed development task.** `RedesignPreviewTest` reproduces them under `app/build/reports/ui-previews`.

| Screen | Small phone | Large type |
| --- | --- | --- |
| Improve Jarvis | [Preview](jarvis-ui-previews/AutonomyActivity-small-phone.png) | [Preview](jarvis-ui-previews/AutonomyActivity-large-type.png) |
| Chat | [Preview](jarvis-ui-previews/MainActivity-small-phone.png) | [Preview](jarvis-ui-previews/MainActivity-large-type.png) |
| Home | [Preview](jarvis-ui-previews/HomeActivity-small-phone.png) | [Preview](jarvis-ui-previews/HomeActivity-large-type.png) |
| Tasks | [Preview](jarvis-ui-previews/TasksActivity-small-phone.png) | [Preview](jarvis-ui-previews/TasksActivity-large-type.png) |
| Settings | [Preview](jarvis-ui-previews/SettingsActivity-small-phone.png) | [Preview](jarvis-ui-previews/SettingsActivity-large-type.png) |
| Chat history | [Preview](jarvis-ui-previews/ChatHistoryActivity-small-phone.png) | [Preview](jarvis-ui-previews/ChatHistoryActivity-large-type.png) |
| House activity | [Preview](jarvis-ui-previews/ProactiveActivity-small-phone.png) | [Preview](jarvis-ui-previews/ProactiveActivity-large-type.png) |
| Accounts | [Preview](jarvis-ui-previews/IntegrationsActivity-small-phone.png) | [Preview](jarvis-ui-previews/IntegrationsActivity-large-type.png) |
| Updates | [Preview](jarvis-ui-previews/UpdatesActivity-small-phone.png) | [Preview](jarvis-ui-previews/UpdatesActivity-large-type.png) |
| Past improvements | [Preview](jarvis-ui-previews/ImprovementsActivity-small-phone.png) | [Preview](jarvis-ui-previews/ImprovementsActivity-large-type.png) |
| Task details | [Preview](jarvis-ui-previews/TaskDetailActivity-small-phone.png) | [Preview](jarvis-ui-previews/TaskDetailActivity-large-type.png) |
| Room details | [Preview](jarvis-ui-previews/RoomDetailActivity-small-phone.png) | [Preview](jarvis-ui-previews/RoomDetailActivity-large-type.png) |
| Home/camera details | [Preview](jarvis-ui-previews/HomeDetailActivity-small-phone.png) | [Preview](jarvis-ui-previews/HomeDetailActivity-large-type.png) |
| Settings selected voice (scrolled) | [Preview](jarvis-ui-previews/SettingsActivity-voice-small-phone.png) | [Preview](jarvis-ui-previews/SettingsActivity-voice-large-type.png) |

All 28 previews were reviewed for layout, readability, accessibility, consistency and navigation. The review corrected clipped Chat welcome copy, truncated selected voice text, undersized form/activity/search targets and a crowded task-detail header. Targeted native-rendering tests now measure these controls and complete text layouts at both font scales, including a shorter Chat viewport. The initial legacy-graphics text measurement was insufficient for wrapping assertions; those tests now use Robolectric's native Android text rendering, as the previews already did.

Home, Tasks and details preserve their offline/freshness labels. Long content remains in scroll views; large-font navigation uses two rows without splitting words. Settings keeps Save and its dirty-state message accessible while the form scrolls. Activity/accounts/history headers keep Back and page actions readable. Improve Jarvis retains separate actions and accessible exact evidence; its long large-font page scrolls. The previews demonstrate initial and selected scrolled states, not every possible server response or dialog. TalkBack speech/focus order and hardware behavior still require device testing.

## Remaining acceptance gates

[Draft PR #155](https://github.com/aaronhall105/jarvis-ai/pull/155) is open. The owner authorized dependency installation on GitHub runners and temporary debug APK signing for automated testing only. The existing workflows run unchanged. Initial [Jarvis CI](https://github.com/aaronhall105/jarvis-ai/actions/runs/47493912153) passed Android tests/builds/lint and quality/security checks; core reported 3,149 passed, 12 skipped, 170 passing subtests and one failure containing the five source-pin differences above. Initial [CodeQL](https://github.com/aaronhall105/jarvis-ai/actions/runs/47493912212) passed. Final-head CI results are reported in the PR checks and PR description after the reviewed corrections and pin update. CodeQL currently analyzes Python; it does not provide Java analysis for these UI changes.

Real-device screenshots, TalkBack traversal, microphone capture/playback, wake-word detection, assistant overlay/system bars on actual Android 16 devices, paired Watch interaction, real slow/offline networks, live Home Assistant/accounts and operator-authorized development flows remain unverified. Native UI/unit tests and unchanged runtime contracts support regression review but do not replace those device/service checks. No app was installed, uninstalled, cleared, merged, deployed or production-signed. The existing installed application and its data were untouched.


## Physical-device test handoff

Ready for an owner-authorized device test once final-head CI is green; not a release recommendation. No installation was performed during this review. Retain the existing working app/data and signing keys. Installation or any production signing remains a separate owner decision.

| Device check | Acceptance condition |
| --- | --- |
| Small display, 200% font, keyboard, gesture/three-button navigation | All controls reachable; no clipped text; single navigation bar; composer/Save clear of keyboard and system bars |
| TalkBack and keyboard/switch navigation | Meaningful labels, selected/expanded/dirty state announced, predictable focus order, complete review evidence readable |
| Chat and Developer sessions | History, attachments, new/clear/delete confirmations, cancellation, mode switching and workspace/session recovery behave as before |
| Microphone, wake word and default assistant | Permission denial/regrant, capture/playback, background wake and overlay retain ownership and return paths |
| Settings and accounts | Save/discard, existing stored tokens, account authorization and connectivity survive without data loss |
| Paired Watch and Home Assistant | Voice handoff, room controls, freshness/offline states and existing notification/task behavior remain correct |
| Slow/offline and development review | Safe unavailable/uncertain states; separate preparation/approval/start/publication; exact evidence and costs accessible; no duplicate write or automatic retry |

The last row's live signed or paid operations need their own existing owner authorization; reviewing a UI is not authorization to execute them. Inherited lint warnings and the lack of Java CodeQL coverage remain visible limitations, not suppressed checks.
