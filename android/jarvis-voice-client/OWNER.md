# Jarvis owner build

Use this phone build alongside Home Assistant Assist. It uses the existing Jarvis
application ID. It replaces the phone UI when installed with the same signing
identity. Only one build can be installed at a time. The default build still
has the original home, voice, update, watch relay and development interfaces.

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
   requires entering a token again. Legacy credentials are never imported.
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

- No push listener, polling in the background, speech, home control,
  development interface, installer or phone relay for the watch. Keep the
  legacy build if the watch depends on that relay. This does not change
  the separate Wear OS app, server services or Home Assistant.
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

    ./gradlew -PjarvisOwner=true :app:testDebugUnitTest :app:lintRelease :app:assembleRelease

The opt-in output is under app/build/owner-app/outputs/apk/release.
The existing release pipeline still selects the legacy build by default.
Tests use synthetic responses, an ephemeral test key and Robolectric.
They cannot certify the hardware Keystore, existing installed signature,
OAuth provider access or a live task decision.

Before rollout, check a trusted Core HTTPS route, verify the installer's
package, version and signing lineage, and exercise lock, unlock, cancelled
authentication, editing, app switching, screen off and restart with throwaway
credentials. Test one disposable waiting request each way against isolated
Core, including a change during review. Verify Assist and watch connectivity
independently. Use the approved release process with an assigned version and
the original signer. Do not uninstall or clear app data to replace the app.
Preserve a compatible signed legacy build and version path for rollback.
