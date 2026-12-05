Prepares **Jarvis 19.0.0-alpha51 (190530)** with the reviewed UI redesign for the existing OTA pipeline. Home/Chat/Tasks/Settings share navigation, Improve Jarvis presents clear next steps with exact evidence available, and Settings makes unsaved changes explicit. Separate preparation, approval, activation and publication authority remains unchanged.

The final acceptance review also fixes an Updates-page error being immediately hidden by refresh. Version metadata and strict version assertions advance together. No backend behavior, runtime deployment, Watch functionality, storage schema, keys, signing workflow or OTA mechanism changes. The existing paired-artifact release requires both version labels; a Watch installation is unnecessary solely for this phone redesign.

Validation:

- 379 Phone, 1 Wear and 30 shared-protocol tests pass locally (410 total).
- Phone/Wear debug and release lint and unsigned builds pass. Zero new lint warnings or errors: Phone 197 → 194 warnings; Wear unchanged at 22.
- All 28 previews reviewed, including corrected large-font text and touch targets. Native layout, navigation, insets, evidence and approval guards remain tested.
- Five protected screen sources were individually reviewed. Reviewed pins remain enforced; this preparation changes only current-release version metadata in the baseline. Historical identity/storage pins and all security checks remain intact.
- Final-head GitHub CI and CodeQL results are reported in the PR checks. CodeQL covers Python, not Java. Required checks must pass again after any merge at its actual canonical SHA.

The [acceptance and release plan](docs/releases/ALPHA51_ACCEPTANCE_AND_RELEASE.md) records source review, live OTA/signing prerequisites, device checks, approval boundaries and data-preserving recovery. [Lint evidence](docs/releases/ALPHA51_LINT_COMPARISON.json), [release notes](docs/releases/CHANGES_V19_0_0_ALPHA51.md), [UI source review](docs/reviews/JARVIS_UI_REDESIGN_REVIEW.md), [pin evidence](docs/reviews/JARVIS_UI_BASELINE_PIN_REVIEW.json), [previews](docs/reviews/jarvis-ui-previews).

**Physical acceptance remains blocked:** neither Samsung device is currently visible to ADB/mDNS/USB. Published Alpha50 artifacts and the Alpha feed were verified; installed versions, signing compatibility, actual OTA channel, TalkBack, voice/wake/assistant, Watch and live service behavior are not claimed verified. No pre-signed higher-code recovery APK exists; ordinary downgrade/uninstall is not an acceptable recovery plan.

Draft only. No merge, production signing, release tag, OTA publication, deployment or installation. Existing installed applications, data, keys and working backend are untouched. Signing, publication and installation require separate explicit approval; the next source approval would authorize only merging the exact green PR head.
