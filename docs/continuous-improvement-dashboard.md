# Continuous improvement dashboard acceptance

The existing Tasks → Improve Jarvis destination displays the Governor's persistent
discovery records. Researching shows available review coverage; Available
improvements shows five suggestions per page, with evidence under Details.
In progress retains the existing protected development controls. Results makes
clear that a prepared change has not been installed or delivered a measured benefit.

The dashboard never treats a discovery record or `approval_available` flag as
execution authority. The existing preparation, approval and activation controls
remain until a separately reviewed bounded grant protocol is connected. This
milestone is not the finished one-button implementation journey.

The API is read-only and authenticated. Read pagination may retry; signing and
execution operations retain their no-blind-retry rules. Empty pages retain refresh
and backwards navigation. Unknown or unavailable coverage is reported honestly.

Validation at this revision:

- 384 phone, one Watch and 30 shared-protocol unit tests passed. Five new tests
  cover multiple suggestions, disclosures, forged authority flags, retry boundaries,
  truthful results and large-text/small-screen accessibility structure.
- Phone/Watch lint and unsigned debug builds passed. Compared by issue ID, message
  and repository-relative location, the warnings match Alpha51 exactly: 69 phone
  and 22 Watch. No baseline or suppression changes were made.
- The changed screen's generated 320dp and large-text previews were visually
  reviewed. Text wraps within the viewport; content scrolls, headings are marked
  for accessibility, and technical evidence stays collapsed initially.
- Product baseline passed with all protected screen pins intact.

Physical-device TalkBack focus, keyboard, connectivity and live services still need
owner-assisted acceptance after an approved installation. No installation, signing,
deployment or production authority changes are part of this dashboard milestone.
PR158 depends on PR157. Both target the canonical branch to use the repository's
existing CI/CodeQL triggers; review the dashboard commit separately from its parent.

## Recorded follow-up: understandable failures and live progress (2026-12-09)

The Alpha52 speech-correction task exposed a user-facing reporting gap. Track this
as a product requirement in the existing improvement backlog; it is not an
approval to run a paid task or publish an application update.

- Show preparation, coding, testing, independent verification and result
  preparation as live stages, with the last confirmed update time. A stale or
  disconnected status must not suggest that work is still progressing.
- Distinguish a verifier/environment failure from a rejected change, an
  interrupted/uncertain operation and an unavailable service. Give the plain
  English reason, whether anything changed, whether a model call completed,
  the recorded cost and the safe next action.
- Results must not collapse every failure into “Checks found a problem.” Keep
  technical logs, hashes, task identifiers and JSON under optional Details.
- A failed task and its approval/spending/reservation history remain visible.
  Refresh never retries execution; a retry or new improvement still requires
  genuine task-specific authorization. Never suggest that an unverified result
  has been installed or delivered a benefit.
- Researching and Available improvements remain useful while another item is
  failed or blocked. STOP, independent review and release approvals retain their
  current authority boundaries.

Acceptance requires UI tests for each failure category, stale/disconnected
progress, duplicate taps, large text and accessibility announcements, plus
cross-checks against the authoritative protected task records.
