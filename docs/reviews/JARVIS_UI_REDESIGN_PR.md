# Guide improvement reviews and unify the Android interface

Jarvis's improvement dashboard exposes technical records and many competing actions on the everyday screen. This change presents the latest request, friendly status and next permitted action, with full envelopes, diff, checks, recovery and setup available in explicit panels. Preparation, spending approval, activation and publication keep their separate existing authorization paths.

Home, Chat, Tasks and Settings now share labelled bottom navigation; Tasks links to Improve Jarvis, Chat moves destructive actions into its confirmed conversation menu, and Settings keeps Save and unsaved-change state visible. Shared styling, scalable targets and inset handling extend to detail, history, accounts, updates and recovery screens. Developer session tools remain accessible. No runtime API, signer, permission, release or worker policy changes.

Validation: 375 Phone tests, 1 Wear test and 30 shared Watch-protocol tests pass. Phone/Wear lint passes with 0 errors (196/22 warnings), and both debug builds succeed unsigned. Native 320 dp and 200%-font previews and detailed validation are in [the review report](JARVIS_UI_REDESIGN_REVIEW.md).

**Review blockers:** the unchanged product baseline rejects five intentional source differences in MainActivity, SettingsActivity, ImprovementsActivity, ChatHistoryActivity and ProactiveActivity. Their exact scope and preservation evidence are documented in the report; no baseline checks were relaxed. GitHub CI/CodeQL and physical-device/live-service acceptance remain pending. This is a source-only change, not release, merge, signing, deployment or installation authorization.
