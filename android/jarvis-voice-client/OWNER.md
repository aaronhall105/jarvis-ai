# Jarvis Owner

Alpha54 is a phone inbox. The distributed package has no home dashboard,
voice capture, developer interface or phone relay for watch voice. The
separate watch app remains in the repository. Stay on Alpha53 if you
require the phone relay. Keep the same phone installation and signing
identity for access to local data.

## Pairing

1. Update in place. Keep your private network connected.
2. Open the private connection page on the same phone, then **Open Jarvis**.
3. Unlock Jarvis and review the server address. **Connect this phone**
   requires device authentication. Unlock again and select **Accounts**.
4. If no previous mobile credential matches, pairing stops. Use the manual
   settings only with a trusted HTTPS address and a privately provisioned
   mobile credential. Never put a token into a message.

The invite proves that the named server knows the existing high-entropy
mobile credential. It cannot grant access by itself. An externally supplied
URL or account callback cannot issue a command. Server setup requires an
operator-configured JARVIS_OWNER_ORIGIN on the private tailnet, an owner
principal and a random mobile token, with the existing callback URLs.
Serve the connection page at /connect.html from /api/integrations/mobile/connect,
along with only the required task and mobile routes. Do not expose the
full server or enable public access.

**Shopping** shows unfinished items from the shared shopping list through
Core. An active Tesco proposal is visible while awaiting a phone decision.
After acceptance, it is visible for up to ten minutes or until Core restarts
or another proposal replaces it. Refresh for current data. No shopping
item, account or order is changed by viewing the list.

**Open Jarvis updates** remains on the locked screen.
The classic interface is preserved in the source tree.
## Using the phone

1. Set a secure screen lock. Unlock Jarvis using a strong biometric or the
   device credential. Anyone able to unlock the device this way can use the
   owner tools. Use a personal phone.
2. **Passwords** works offline. Add a service, login and password. Tap **View
   or edit** to reveal a password for 15 seconds, change it or delete it.
   Save and unlock again. The encrypted vault is local and excluded from
   backup and transfer. Keep a separate recovery copy of credentials.
   Clearing app data, uninstalling, losing the phone or resetting the screen
   lock can permanently lose access. There is no remote password recovery.
3. **Accounts** accepts a trusted, direct HTTPS Core origin and the existing
   Core mobile token. Provision these privately. An HTTP host, a Home
   Assistant URL and a developer credential are unsuitable. A new address
   requires entering a token again. The verified pairing flow can reuse the existing mobile credential.
   Forgetting an address only removes this local connection.
4. Connect or reconnect Google or Microsoft if Core offers it. Google requests
   Gmail, Calendar and Contacts reads. Existing grants may be broader.
   Microsoft requests offline access and mail read, write and send permissions.
   Review the provider consent screen. Returning from the browser locks
   the app. Unlock and refresh the account state from Core.
5. **Approvals** lists the current waiting tasks returned by Core. Open a
   request to see its latest description and steps. Only decide on a clear,
   complete request. Confirming a single plan step can resume that plan.
   Accept and Decline each require a fresh phone authentication. Check the
   task outcome in Core after an interruption or an unknown result. Do not
   repeat an uncertain action.

## Boundaries

- The owner inbox refreshes on demand. It has no background listener.
  Existing notification and watch routes are unchanged.
- A password saved here does not sign Core into a website. There is no web
  autofill, payment submission or direct checkout. Tesco list decisions use
  the existing Home Assistant phone notification. Checkout stays with Tesco.
- Only explicit interaction and single-step plan decisions use the mobile
  task routes. Group mail actions and unrelated authorisation routes
  remain outside this inbox. No Guardian grant is issued by this build.
- The client checks the full task again before posting. Existing Core
  confirmation endpoints do not atomically bind a decision to a specific
  snapshot. Do not use this client as the sole control for high-impact work.
  Require a server-side revision check with a single-use, owner-bound
  approval before supporting transactions. A mobile bearer credential
  continues to convey the existing server-defined authority.
- The vault stores one authenticated encrypted record in Android no-backup
  storage. Device authentication is required for key use. Unlocked data is
  held in app memory for the session. It locks on leaving the foreground
  outside a system authentication prompt or after 90 seconds of inactivity.

## Build and verify

From this directory, on the usual Android toolchain without signing secrets, run

    ./gradlew :app:testDebugUnitTest :app:lintRelease :app:assembleRelease

Use the normal paired Android release workflow for OTA. Test and build the Owner app with the following command.

    ./gradlew -PjarvisOwner=true :app:testDebugUnitTest :app:lintRelease :app:assembleRelease

The second build under app/build/owner-app is the distributed phone build.
The original client is compiled and checked separately as a compatibility
reference. Only the existing protected release pipeline may publish updates.
Use disposable credentials for handset verification. Do not uninstall or
clear application data to switch builds. Data-preserving rollback requires a
newer signed release.
