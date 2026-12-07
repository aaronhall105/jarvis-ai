# Alpha52 bounded worker identity correction

The completed PR164 recovery retains the four original uncertain outcomes and
appends independently verified non-success/replay-denied evidence. Both retained
recovery transactions, historical spending, reservations and approvals must stay
intact. This change does not repeat recovery or activate implementation.

The final activation inspection found a separate source incompatibility:
`autonomy_guardian.validate_identity` requires the dedicated, non-login
`jarvis-autonomy` system account to have a UID strictly between 0 and 1000.
Production uses UID 995 and owner UID 1000. `ImprovementGrants` incorrectly
required both the owner and worker UIDs to be at least 1000. Consequently the
protected adapter would reject its own installed policy with
`improvement_identity_policy` before making offers available.

The rejection was reproduced from the installed policy and validated account
using the constructor with `initialize=False`, without opening a journal,
submitting an approval or contacting a provider. No activation was attempted.

The correction aligns the worker constructor check with Guardian's existing
system-account range. The owner remains an integer UID of at least 1000. Root,
booleans, strings, floats, negative IDs, owner/worker collisions and human-account
worker UIDs remain rejected. Production still obtains the worker UID exclusively
from the protected installed policy, which independently checks it against
Guardian's account, group, home and non-login-shell validation. IPC cannot choose
the worker identity. Exact peer matching, enrolled-owner signatures, task leases,
revocation, scope, spending and independent result verification are unchanged.

Isolated grant, service, HTTP, experience and mobile qualification fixtures use
UID 995. Existing tests therefore exercise real disposable owner signatures,
multiple queued approvals, duplicate suppression, interrupted work, failed tests,
STOP/revocation, restart recovery and protected result preparation under the
production identity layout. No fixture signature or simulated result is submitted
to a live service. Additional tests reject invalid constructor identities before
any journal/schema change and reject root, owner and other peers at admission.

The installer freezes the actual 49-file PR164 predecessor as bundle
`a5f40a67940811e2d624205a22665fb7683ff5dd2ec8087cf735d92df9c91484`.
The new reviewed payload changes only `supervised_development_grants.py`.
Predecessor verification reconstructs every installed payload byte and mode;
editing a file and rewriting its manifest hash still fails. Migration tests
preserve original calls, reconciliation receipts, both historical recovery
transactions and Guardian state. Earlier predecessor pins remain frozen.

Merge, protected installation and activation still require their applicable owner
authorizations. Any subsequent continuation must start from the actual recovered
state, verify the existing receipts read-only, and never rerun either obsolete
recovery or activation helper. A new source-bound sealed worker snapshot and
mobile qualification are required for the final merged source. Research stays on
its independent schedule; stale findings/approvals are not silently rebound.

The already approved activation limits remain: a $1 total implementation tranche,
$0.25 maximum and one model call per improvement, no automatic refill, a 120-second
model deadline, and 300 seconds for mobile verification. Approved worker resources
remain 4 GiB memory, no swap, 400% CPU and 512 tasks. This PR changes none of those
settings and grants no automatic merge, publication, signing or deployment rights.
