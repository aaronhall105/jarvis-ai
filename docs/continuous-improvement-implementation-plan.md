# Continuous improvement with one implementation approval

Planning baseline: canonical `ab84c54f0eb1eebe20250c340124254bfa7515c2`
(published Alpha51). This is an implementation specification, not an enabled
feature, live authorization, budget increase, deployment or release. Existing
Guardian, operator enrollment, signing keys, app data and running services remain
unchanged. The requirements below govern implementation acceptance.

## Required product behavior

Jarvis maintains an ongoing, evidence-based improvement program across its whole
authorized system: Android app, UI/accessibility, Watch, backend, voice, memory,
intelligence, integrations, reliability and performance, including the host and
service configuration relevant to those capabilities. It must find opportunities
when services are healthy, not only react to errors.

The app presents a persistent, prioritized collection of improvements. An item
awaiting approval, running, failed, awaiting reconciliation or awaiting release
must not stop unrelated observations, research or proposals. Only an actual
dependency, shared safety boundary, exhausted shared budget or explicit STOP may
block the relevant work; the reason must be visible and accurately scoped.

Each ordinary improvement has ONE **Approve** button. It authorizes the described,
bounded implementation, including authorized preparation, coding, bounded repairs,
testing, independent verification and preparation of the result. It must not
merely create another approval request or require separate Prepare/Start clicks.
Required operating-system authentication of the enrolled owner's key remains.

Extra implementation decisions are reserved for material scope/authority/budget
changes. Protected merge, production signing, release publication, deployment and
installation retain their existing approvals. Emergency STOP and revoked authority
always take precedence. No synthesized owner signatures, simulated live approvals,
optimistic UI authorization or relaxed checks are permitted.

The app is the ordinary management interface. Setup and protected infrastructure
upgrades are separately reviewed rollout work, not recurring terminal tasks for
each improvement. Technical details remain available under **Details**.

## Source findings and reuse

These are source findings, not a claim that the currently installed host matches
the repository or that any service has been enabled.

| Existing component | Retain and extend | Gap established by source inspection |
| --- | --- | --- |
| `developer_gateway/autonomy.py`, `observer.py`, `autonomy_host.py` | Governor roadmap, typed observations, evidence deduplication, scheduled collection | Current coverage is selected health booleans; six-hour observation loop makes no research-provider calls. Research selects a fresh unhealthy CURRENT goal and prioritization stops selecting CURRENT while any goal is RESEARCHING. |
| `bridge/app/research_engine.py` | Existing research/provenance/caching interface | Wire bounded scheduled questions into this interface; do not create a second research agent or autonomous engine. |
| `bridge/app/self_improvement.py`, `development_requests.py` | Durable candidates, original evidence, requests, scope review and history | Link proactive findings and user requests without duplicating claims or letting legacy workers execute supervised work. |
| `tools/supervised_development_controller.py`, `supervised_development_runtime.py` | Authoritative lifecycle, call ledger, admission, recovery and isolated worker orchestration | `pending_owner_task()` publishes one APPROVAL_REQUESTED task; `_existing_task()` selects one outstanding task across approval/running/review/reconciliation states. Neither is a multi-item product queue. |
| `tools/supervised_development_product.py`, broker/operator modules | Real owner signature, exact task/source/scope binding, replay protection, Guardian fences | Current preparation, coding admission and activation are different signed operations. A UI-only shortcut cannot combine their authority. |
| `tools/supervised_development_pipeline.py`, worker/review/environment modules | Bounded edits, reserved provider calls, isolated tests and trusted review receipts | Add durable scheduling around these boundaries; retain uncertain-outcome/no-replay behavior and independent verification. |
| `bridge/app/development_scope.py` and its protected installed copy | One canonical scope policy, exact paths, protected exclusions | Allowed suffixes currently exclude Java/XML/Kotlin Android sources. Broadening all paths or trusting a candidate's requested scope is unacceptable. |
| Existing development integration/publication services | Separate credential custody, exact result validation, effect journal, draft PR handoff | Current draft-PR handoff requires a separate owner signature. A narrowly delegated result-preparation capability needs explicit protocol support if it is included in ordinary approval. |
| Android `ImprovementsActivity`, `AutonomyActivity`, `AutonomyControl`, API clients and labels | Existing navigation, enrolled Keystore signing, authenticated transports and disclosure components | Current flow exposes Review plan, preparation, approval, activation and Send for review. Replace the ordinary flow only when the new server-enforced contract exists. |

Keep the existing journals in their trust domains: observer evidence, Core
candidate records, protected controller/admission records and integration effect
journal. Give them stable cross-references and one app projection. Do not create
a competing backlog authority, copy protected ledgers into the UI, or merge their
databases merely to simplify presentation. Documentation such as
`SELF_IMPROVEMENT.md` describes older workflows; use current executable contracts
and verified installed state when planning migration.

## 1. Discovery coverage and economical scheduling

Extend the Governor's existing scheduler with persistent review cursors, next-due
times, source fingerprints and component coverage records. Proposed initial
cadence: retain six-hour cheap health reviews; run one bounded rotating source
review slice daily; aim to cover every registered component within a week when
resources and the configured budget permit. Event-driven reviews coalesce repeated
failures, corrections, regressions and relevant source changes. These are proposed
policy defaults, not authorization to enable services or spend money now.

| Review area | Evidence and useful measurements |
| --- | --- |
| Android and UI | Relevant source diffs, crashes, navigation/layout tests, small-screen/large-text/accessibility checks, startup and responsiveness |
| Watch | Phone/Watch protocol compatibility, reconnect/cancellation tests, voice round-trip and resource-use evidence |
| Voice | Authorized aggregate latency/error data, interruption/capture tests, wake-word reliability and background-listening constraints |
| Memory and intelligence | Retrieval/evaluation failures, relevance/accuracy measures, repeated corrections, reasoning/task-completion regressions |
| Backend and host | Read-only service health, queue delay, CPU/memory/storage pressure, safe dependency/version inventory and failure patterns |
| Integrations | Contract changes, documented API compatibility, authentication/freshness failures and local/remote connection reliability |
| Cross-system quality | Security findings, integration regressions, reliability trends, cost/latency tradeoffs and missing capability coverage |

Use model-free collection, static checks, existing tests, cached evidence and
incremental diffs first. Research/model calls require a specific unanswered
question or a due bounded review, an evidence/source fingerprint and an admitted
budget reservation. No continuous model heartbeat, repeated unchanged prompts,
per-screen-refresh research or model calls just to produce a reassuring status.

Maintain independent scheduling capacity for discovery and implementation.
Partition the existing global ceiling into bounded research and implementation
allocations, reserving room for verification. Do not increase the ceiling or
borrow across limits without authorization. Include API/search usage, model calls,
tokens, time, verification work and retries; enforce host CPU/I/O limits too.
Uncertain charges remain reserved until reconciled. Unknown pricing or exhausted
budget pauses paid work, while permitted cheap observations can continue. Report
budget pauses and overdue component reviews honestly; never invent coverage.

Collect only allow-listed, authorized sources. Whole-system coverage does not
mean arbitrary filesystem access, secret ingestion, recording microphones,
changing household devices, or sending private conversations to a model. Prefer
redacted aggregates and synthetic evaluations. Treat external documents and model
suggestions as untrusted evidence with provenance, never executable instructions.

## 2. A durable multi-improvement backlog

Extend existing records with stable improvement ID, component(s), source/evidence
fingerprints, problem, expected benefit, confidence, priority explanation, scope
revision, dependencies, cost/time limits, acceptance measurements and task/result
links. Preserve original evidence and audit history. Deduplicate by meaning and
evidence; meaningful new evidence creates a revision rather than silently
overwriting the previous proposal or resurrecting a rejected unchanged idea.

Prioritize safety/reliability and user impact, then evidence confidence, expected
benefit, cost and dependency readiness. Include aging/rotation so a noisy component
does not monopolize research. Maintain multiple real suggestions; do not fabricate
items to fill a quota or treat the first pending item as the entire backlog.

Use separate durable discovery and implementation states. Implementation states
include: proposed, approved/queued, preparing, coding, verifying, ready for release,
blocked, failed, reconciliation required, cancelled and released/observing.
Research waiting or failing does not overwrite implementation status. Display all
items through paginated/filterable APIs instead of a single pending envelope.

Use transactional claims, bounded leases and idempotency keys in the existing
stores. Run one implementation worker initially; queue independent approved jobs
fairly. A pending or failed job owns no global execution slot. An uncertain job
retains its own spend/effect reservations; free unrelated slots only after its
process is proven stopped and isolation is intact. A shared Guardian trust failure
stops execution, not merely one card. Unrelated read-only discovery remains
possible only when its separate safety and resource conditions permit.

Resume known local stages safely after restart. Reconcile an uncertain provider,
GitHub or privileged effect by its existing operation ID; never replay it because
the app reconnects or a lease expires. Cancel/STOP remains available in the app.

## 3. One genuine implementation authorization

Introduce a versioned, domain-separated **bounded improvement grant** in the
existing protected broker protocol. Name/schema are finalized in security review;
legacy signatures are not reinterpreted or automatically upgraded.

Before displaying Approve, deterministic preparation produces a feasible,
reviewable offer: goal, expected benefit, affected components, acceptance criteria,
plain-language limits, estimated cost and hard maximum. Read-only readiness checks
must not start paid work, mutate protected task state on GET, or start an approval
countdown. Research needed to scope a proposal consumes only its separately
configured discovery allowance. Missing prerequisites show a truthful blocked
reason, not an approval button that only creates another request.

The enrolled owner signs one canonical envelope binding:

- Improvement ID and revision, proposal/evidence digest, immutable source identity,
  exact allowed edit paths and permitted operations; exclusions and acceptance
  criteria are part of the reviewed scope.
- Model/provider choices allowed by protected policy, maximum calls/tokens/cost,
  execution time, repair/retry allowance and required verification stages.
- Task identity, owner/key identity, policy version, revocation epoch, request
  nonce, validity interval, exact result destination and explicit exclusions of
  merge, production signing, release, deployment and installation authority.

The protected operator/broker verifies that signature and atomically records the
grant, reserves its budget and queues the task. Worker execution uses a derived,
single-task admission receipt; the worker cannot approve itself, sign as the owner,
select another task, enlarge policy, or turn this into general Guardian RESUME.
Preparation and execution become internal states authorized by this one grant.

Guardian activation is still a protected operation. The new grant explicitly
authorizes only the task's bounded execution lease; only the trusted broker may
create that lease after fresh trust/readiness checks. Admission remains bound to
the actual Guardian execution generation. Design and test a separate protected
revocation epoch so routine completion of task A does not invalidate the owner's
queued grant for B or accidentally activate B. Emergency STOP/revocation invalidates
outstanding execution rights; nothing automatically restarts through that boundary.
Old generation-bound approval protocols retain their existing rejection semantics.

Keep source pinning explicit. Execute against the approved immutable base. Do not
silently rewrite approved source bindings when canonical advances. Any later
integration/rebase must be within an explicitly authorized policy and independently
verified; otherwise show the actual material change for approval. Cosmetic status
updates, deterministic readiness checks and permitted repair attempts need no new
decision. Additional files, capabilities, spending, weaker checks, changed goals or
unprovable source/authority changes do.

Result preparation is automatic. Retain an exact diff, source identity, check
evidence, cost ledger and independent-review receipt. If the reviewed grant includes
a draft PR, bind it to the fixed repository/base/task branch and allow the existing
separate integration identity to submit only that verified result. Its derived
receipt must reference the original real owner grant and exact result hash; it is
not a fabricated second owner signature. Keep effect reconciliation and credential
isolation. No arbitrary GitHub operations, merge, release or deployment capability
is delegated. Until this protocol exists, keep the current PR-publication gate;
do not hide or automatically click it as a shortcut.

## 4. Whole-system implementation and independent verification

Separate broad read-only review coverage from narrow implementation permission.
Add reviewed component profiles to the existing shared scope policy and protected
installed copy. Android/Watch work requires exact source/resource paths and the
existing Android tests/build verification. Backend, memory and integration work
uses its appropriate existing regression and isolation checks. Host configuration,
approval/Guardian code, credentials, workflows, verifier configuration and release
controls remain protected; ordinary grants cannot edit the machinery enforcing them.

Never broaden the old Python allow-list to arbitrary machine paths. Preserve
symlink/path protections, new-file rules, storage contracts, enrolled keys and
product/security baselines. Intentional protected-baseline changes require their
existing explicit review/evidence process; workers cannot regenerate pins or
suppress failing checks to manufacture a pass.

Use existing credential-free worker isolation and trusted review infrastructure.
The independent verifier rederives source, diff, scope, checks and result identity
outside the coding worker's authority. Candidate-authored tests or success flags
are not sufficient evidence. Preserve trusted regression suites and add meaningful
adversarial/integration checks. Any independent model review must be separately
isolated, read-only and charged inside the authorized budget; model agreement is
not a substitute for deterministic verification or protected human release review.

## 5. App experience and truthful benefits

Extend the existing Improvements/Development destinations into one coherent
product view with four plain-language sections:

| Section | What the owner sees |
| --- | --- |
| Researching | Areas being reviewed, useful findings, next scheduled checks and any resource pause |
| Available improvements | Multiple prioritized cards showing problem, expected benefit, affected area, maximum cost and one Approve button |
| In progress | Approved tasks with understandable stages, remaining limits and Pause/Cancel/STOP where appropriate |
| Results | Prepared changes awaiting protected release, plus released improvements and measured benefits |

Example card: “Make Watch voice reconnect more reliably. Affects Watch connection
handling. Maximum cost: [verified bound]. Success: the existing reconnect tests
plus the stated regression pass.” Its single Approve starts the bounded task.
Avoid engineering terminology in the main flow; show hashes, paths, signatures,
logs, test reports and budgets in Details. Keep the actual commitment and maximum
cost visible before approval, rather than burying them in optional disclosures.

After approval the card becomes a durable progress view, not another approval
form. Network loss returns the saved receipt/status; it never resubmits signing or
paid execution blindly. Ordinary task preparation and verification are automatic.
Protected release actions get clearly distinct, plain-language approval controls.

“Ready to release” is not “Improved.” Attribute achieved benefits to an approved
released/installed revision and before/after measurements; distinguish synthetic
test predictions from observed results. Missing device/live-service measurements
remain pending. Preserve historical failures and honest uncertainty.

Require enrolled-owner authority at the server/broker for every approval. Simpler
screens or possession of the phone confer no additional rights on children or
other users. Keep accessible labels, large-text/small-screen layouts, stable focus,
48 dp targets, consistent Back navigation and stale/offline states.

## Delivery order and acceptance gates

| Work package | Concrete deliverable | Required acceptance |
| --- | --- | --- |
| 1. Contract and persistence | Threat model, versioned grant schemas, journal migrations, stable cross-store IDs and component profiles | No existing authority/data is lost or upgraded implicitly; old clients fail closed for unsupported capabilities |
| 2. Continuous discovery | Broader typed adapters, rotating source reviews, scheduled ResearchEngine integration, durable prioritized backlog | Pending/failed/active items do not block unrelated discovery; no model heartbeat; budgets and coverage are measurable |
| 3. Bounded execution grant | Protected approval/admission/Guardian lease integration and fair controller queue | One owner decision admits exactly the reviewed task; unrelated queued grants survive normal task completion; STOP/replay/scope/cost failures deny |
| 4. Automatic result preparation | Existing worker, bounded repairs, independent verifier and scoped integration handoff | Real verified result without Prepare/Start/Send-for-review loops; no production authority is granted |
| 5. App integration | Four sections, multiple cards, one Approve per ordinary improvement, optional details and truthful results | Physical owner journey, accessibility and reconnect checks; unauthorized users cannot sign or change authority |
| 6. Reviewed rollout | Backward-compatible source changes, exact CI/CodeQL, protected broker migration and approved app/backend deployment as needed | No live activation, spending, migration, backend change, signing, publication or installation is inferred from this plan |

Discovery and app/read-model development can proceed independently of privileged
protocol implementation. Do not release the one-button promise until the full
server-enforced path passes. The scope of the initial platform change itself
includes protected authorization machinery and must be security-reviewed; that
one-time rollout must not become repeated engineering decisions for each ordinary
improvement. Prefer a small end-to-end tested slice before expanding all profiles.

Use existing test suites for Governor/observer, research, improvement scope,
controller/runtime/broker, call budgets, process isolation, integration effects,
Android approval contracts and accessibility. Add scenario tests proving:

1. A waits, B fails, C runs, and discovery still records/prioritizes unrelated D/E;
   all identities/order/costs survive restart and reconnect.
2. One real enrolled-owner task grant leads to preparation, bounded implementation,
   independent verification and a prepared result without another ordinary approval.
3. Duplicate taps/timeouts/restarts cannot duplicate provider calls, costs, work,
   draft PRs or authority. Uncertain effects reconcile instead of replaying.
4. Scope expansion, budget exhaustion, stale/revoked authority, changed source,
   malformed grants, forged receipts and untrusted Guardian state fail closed.
5. Task A cannot consume task B's grant or budget. Routine task completion does
   not invalidate unrelated queued grants; emergency STOP prevents further execution.
6. Fake coding-agent success and candidate-modified tests cannot satisfy the
   independent verifier. Protected baseline/security failures remain failures.
7. Time advances and unchanged evidence triggers no repeated model calls; each
   component gets its configured review opportunity, or an honest overdue reason.
8. Android/Watch/backend component profiles reach the appropriate tests while
   forbidden paths, secrets and release operations remain inaccessible.
9. Children/non-owners cannot approve through either UI or direct API calls.
   Physical small-screen, large-text, TalkBack and offline journeys remain usable.
10. A prepared diff or healthy service alone never appears as an achieved benefit;
    release identity and measurements are required.

Tests use isolated test identities/state and provider fixtures, never production
owner approvals or paid live requests disguised as tests. Existing tests and
security protections are retained. Live spending, protected migrations and release
operations occur only after their specific reviewed authorization.
