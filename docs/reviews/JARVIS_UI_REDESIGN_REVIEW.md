# Jarvis UI redesign — source review

This change implements the redesign brief in the existing Android application. It is not a release or installation authorization. The source branch is `design/simple-ui`; its starting point and the canonical remote head verified on 2026-12-05 are `8c4ee2e63e8a01194c7611675a3800ca29a4d4bc` (PR154).

## What changed

- **Improve Jarvis:** latest request, friendly state and next valid action; deliberate disclosures for recovery, setup, complete envelopes, proposal diff, checks and receipts. Material costs, provider-call limits and execution time remain outside disclosures before preparation or development approval. Preparation, approval, activation and publication remain separate confirmations. Unconfirmed request submission offers read-only status recovery, not resubmission. Running/review states cannot offer an old approval; confirmation handlers also reject duplicate taps or a replaced task.
- **Primary screens:** one labelled Home/Chat/Tasks/Settings navigation bar; it moves to two rows at large font sizes and hides for the Chat/Settings keyboard. Chat's conversation menu retains clear-chat confirmation and the existing Developer session actions. Tasks exposes Improve Jarvis and uses Needs you/In progress/Scheduled/Finished labels with the existing filter identifiers. The whole task body scrolls so large text does not leave task details in a tiny viewport. Home retains its data and controls, with attention items before other sections when present.
- **Settings:** shared controls, persistent Save, explicit unsaved state, and keep-editing/discard navigation decisions. AndroidX's existing back dispatcher handles system Back. Existing saving, permissions, wake-word, voice, connection, account, developer and diagnostics actions remain.
- **Secondary screens:** shared colours, button styling, larger targets and scalable headers in history, activity, accounts and past improvements; bottom navigation retained in Home/room details; task details and updates receive system-inset handling. Update verification, download and installation handlers are unchanged.

## Protected behaviour and source review

No changes to package/version identity, manifests, permissions, launcher/default-assistant intents, production signing configuration, Android Keystore implementation, stored-data formats, server APIs, release workflows, worker scope, Guardian/broker/Gateway policy or credentials. No modification of PR153 or candidate 90 history.

The following source files are byte-identical to the starting commit: `AutonomyClient`, `AutonomyControl`, `AutonomyPresentation`, `DevelopmentProposal`, `DevelopmentRequestStore`, `SecureStore`, `VoiceService`, and `DeveloperClient`. All Wear and wearprotocol production sources are unchanged. Original request identity, expiry, signatures, evidence validation and publication-receipt predicates remain in those existing implementations.

The baseline manifest is **unchanged**, and verification intentionally remains blocked on five reviewed UI source differences:

| Pinned source | Exact scope requiring baseline review | Preservation evidence |
| --- | --- | --- |
| `MainActivity.java` (digest) | Bottom navigation attachment/IME insets, 56 dp mic target, blue send action | Existing composer, voice-entry, keyboard, routing and session tests pass; actual handlers unchanged |
| `SettingsActivity.java` (digest) | Shared styling, Save/status placement, in-memory dirty comparison, labelled controls and back/navigation protection | Save implementation retained; existing integrations and settings assertions plus unsaved-navigation/back tests pass |
| `ImprovementsActivity.java` (digest) | Shared tokens/buttons, scalable targets and large-font header | Request/approval/deploy/archive/restore handlers unchanged |
| `ChatHistoryActivity.java` (exact source) | Shared tokens, buttons, 48 dp targets, menu icon and large-font header | Existing chat-history deletion tests pass; history/data handlers unchanged |
| `ProactiveActivity.java` (exact source) | Shared tokens/buttons, scalable targets and large-font header | Settings, notification and event handlers unchanged; existing proactive policy tests pass |

All other product-baseline assertions, Android identity checks and release-workflow checks pass. Do not regenerate the pinned values to make CI green without review of these exact changes.

## Validation

- Phone: **375 tests passed**.
- Wear: **1 test passed**; shared Watch protocol: **30 tests passed**.
- Phone and Wear Android lint: **0 errors**, 196 and 22 warnings respectively. No lint suppression or lint baseline was added.
- Phone and Wear debug builds: successful, **unsigned**. `apksigner verify` rejects both unsigned outputs; no certificate/signature was added. No APK is committed or published.
- Existing `DevelopmentProductUiTest` and `AutonomyInteractionUiTest` retain their guard/identity assertions; only intended display expectations were updated. New coverage checks disclosures, complete selectable envelope/diff access, prominent limits, unknown states, in-progress approval suppression and duplicate confirmation protection.
- Existing Home/Chat/Tasks/Settings regression suites pass, including `PremiumShellAndInputTest`, `GroundTruthPhoneExperienceTest`, `HomeExperienceUiTest` and `IntegrationsSettingsUiTest`. Added coverage checks one navigation system, 48 dp targets, 320 dp layouts, 200% fonts, IME/system insets, recovery routing and unsaved settings.
- `git diff --check`: passed.
- Product-baseline command: **failed on the five pinned source differences above**. The seven existing baseline test functions were also executed unchanged using Python's standard-library test runner (pytest is not installed): six passed, the mandatory-source assertion failed on those same conflicts.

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

## Remaining acceptance gates

Protected GitHub CI and CodeQL have not run for this branch. Opening a PR automatically invokes `.github/workflows/jarvis-ci.yml`, which installs dependencies on its runner and executes signed debug builds by default. Owner approval is required for that step under the explicit prohibition on signing or installing anything. The workflows have not been changed or bypassed. CodeQL currently analyzes Python; it does not provide Java analysis for these UI changes.

Real-device screenshots, TalkBack traversal, microphone capture/playback, wake-word detection, assistant overlay/system bars on actual Android 16 devices, paired Watch interaction, real slow/offline networks, live Home Assistant/accounts and operator-authorized development flows remain unverified. Native UI/unit tests and unchanged runtime contracts support regression review but do not replace those device/service checks. No app was installed, uninstalled, cleared, merged, deployed or production-signed. The existing installed application and its data were untouched.
