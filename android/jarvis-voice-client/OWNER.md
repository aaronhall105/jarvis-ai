# Jarvis Owner

Alpha60 is a phone inbox with four tabs and Settings at the top right. The distributed package has no home dashboard,
voice capture, developer interface or phone relay for watch voice. The
separate watch app remains in the repository. Stay on Alpha53 if you
require the phone relay. Keep the same phone installation and signing
identity for access to local data.

## Automatic connection

Update in place and unlock Jarvis. The phone first looks for its paired
server on home Wi-Fi. Away from home keep Tailscale connected. No DNS setting
or browser is required. The first successful home connection saves private
routing hints for later remote use. If the old app stored a private server
hostname, the app can also start on the VPN using its internal resolver.
A phone without a saved mobile credential needs one-time secure provisioning.
Passwords remain usable locally.

The automatic path checks the signed origin proof at /connect.html before
sending credentials. IP hints select the route. TLS still verifies the
original hostname. Refreshing a list can trigger one automatic reconnection.
Sign-in starts and decisions are never replayed on a new route. Choose
Settings → Connection settings → Forget connection on this phone to stop
automatic reuse. No legacy setting or password is deleted.

### Operator setup

The optional Linux helper owner_lan.py relays encrypted bytes to this
machine's existing private Owner listener on TCP 18811. Use only on a trusted
private network. Keep public forwarding and Funnel off. Bind UDP 18811 to
the home address and its subnet-directed broadcast, TCP 18811 to the home
address alone. Allow only the trusted subnet. Initial discovery needs peer
traffic, directed broadcast and clocks within one minute. Valid discovery
opens a two-minute connection window for the sender. Core still checks
authorisation for every private request.

Use a private JSON file outside Git with mode 0600. Its keys are home
(private IPv4 with prefix), remote (this host’s Tailscale IPv4), origin
(HTTPS Owner URL including port 18811) and discovery (lowercase hex
HMAC-SHA256 of the ASCII label jarvis-owner-discovery-v1 keyed by the
existing high-entropy mobile token). Protect the derived key. Never put
the mobile token in this file. Run the helper as an unprivileged service
with the file path as its only argument. Update the settings if addresses
or the mobile token change. Stop the helper to withdraw LAN access. The
VPN route remains separate.

## Optional manual pairing

1. Update in place. Keep your private network connected.
2. Open the private connection page on the same phone, then **Open Jarvis**.
3. Unlock Jarvis and review the server address. **Connect this phone**
   requires device authentication. Unlock again and select **Accounts**.
4. If no previous mobile credential matches, pairing stops. Use the manual
   settings only with the private HTTPS .ts.net address on port 18811 and a privately provisioned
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

An old manual IP is ignored after the update. The encrypted record stays
intact. Use your existing installation and unlock once on home Wi-Fi before
travelling. Select Settings to check which route was verified.

Tap a shared item to rename, complete or remove it. Each change needs
phone verification. Core checks the item again and reads back the result.
Refresh after an uncertain response. Concurrent household edits may still
race a service call.

**Shop with Samsung Food** opens an Owner review. Up to 100 single-line
items are supported. Missing IDs, duplicate IDs and ambiguous line breaks
disable the option. No item is silently dropped. Prices, availability,
quantities and substitutions need your review. No order or delivery is
confirmed here. Existing Tesco browser stops remain unchanged.

- **Manual import** works with existing editable lists. On confirmation the
  phone rechecks item IDs, order and names, copies names to the Android
  clipboard with a sensitive flag, locks Owner and opens Samsung Food.
  Keyboard and clipboard history may retain them. In Saved, choose +,
  then Create new recipe. Paste the list into Ingredients, check each
  line and keep it private. Add the ingredients to a shopping list.
  [Samsung Food bulk paste instructions](https://support.samsungfood.com/hc/en-us/articles/18365401619348-How-to-Create-Your-Own-Recipe-with-Recipe-Builder)
- **Send list for matching** requires approved
  [Whisk Graph access](https://docs.whisk.com/shopping-list-mobile-api/overview).
  This is off by default. Only after provider approval and staging checks,
  inject JARVIS_FOOD_TRANSFER_TOKEN as a private Core runtime secret, never
  into a client or source file. Use a single Core worker and allow only the
  owner-authenticated POST /api/integrations/mobile/shopping/food on the
  existing private connection. An editable read returns a three-minute
  single-use ticket bound to the principal and list. On confirmation Core
  checks the list again, sends just the item strings and returns a validated
  mobile landing link. This link can appear in browser history. Never log
  the link, ticket or contents. Removing the credential and restarting Core
  returns the app to manual import. Never substitute a retailer password.

Use a test list and verify product matching and retailer availability
before relying on either path. Check whether Tesco is offered for your
location. Review the basket, select delivery and pay at the retailer.

**Shop manually** opens the retailer chooser. It never prepares a basket.

On a compatible Core, **Order shopping** can request a private sign-in screen when
the browser is idle. This prepares the Ubuntu browser on a background thread.
When it is ready the unlocked Shopping page offers **Continue to Tesco**.
An existing verified shopping session can skip this prompt. A blocked or
unavailable browser cannot start an order.

**Continue to Tesco** requests a [browser-owned Android tab](https://developer.android.com/reference/androidx/browser/customtabs/CustomTabsIntent)
from Chrome or Samsung Internet for the paired private screen. Keep Tailscale
connected. You are controlling the Ubuntu browser. Check the actual Tesco
address in that browser before signing in. Only you should enter Tesco details
and complete verification. No Jarvis login form, password transfer or saved
account autofill is involved. Stop on a restriction or security challenge.

Return to Groceries, close the tab, unlock Jarvis and go to Shopping. If you
started from the list, choose **Hand back & prepare basket** to allow one
preparation attempt. Jarvis checks the browser, item names and IDs and requests
a fresh ticket. If you used **Sign in at Tesco** on its own, **Hand back to
Jarvis** just returns browser control. Cancelling cannot start a basket job.
If the screen was prepared while the app locked, unlock and reopen Shopping
to resume an existing handoff while it is valid. No browser link or sign-in
code is stored across process death. There is no background sign-in notification.

Review verified additions. The owner chooses delivery, places the order and
pays. Never replay an uncertain request.

This update does not start a stopped browser service or enable persistent
sign-in. If the browser is unavailable, list editing and manual shopping
remain separate. A safety stop does not identify who stopped the session.

For a separate Assist Tesco request, approve the list in the original
phone notification. Refresh Shopping and use **Open Tesco manually** while
the approved list is current. A copied price review also has direct links
to open the retailer's existing basket.

The manual option is a local choice to continue to the shop.
It does not approve a payment, reserve a slot, send the full list or fill
a basket. You add items and confirm checkout on the retailer site.

To review prices, select and share plain text from the basket to Jarvis
or use **Shopping → Import basket** and paste. Select item labels with
GBP amounts, delivery, the total and optionally the slot. Exclude private
details. Use one amount per line, for example “Bread £1.25” or
“Total £13.50”. The review runs on the phone and does not fetch a website,
read your clipboard in the background or save the basket. Clipboard copies
may persist outside the app. It cannot read screenshots or a link alone.

A preview may miss lines. It shows the total from the selected text only
when clearly labelled. It never infers a final bill by summing product
prices. Verify all products, fees and delivery details with the retailer.
Manual estimates remain optional and local. Checkout stays with the shop.

After the shop confirms delivery, use **Add confirmed delivery** or share
the slot as plain text to Jarvis. Include the year and both times, e.g.
15 January 2027 10:00–11:00. Check the London time, choose a calendar
and authenticate before saving. Only the title and times are sent for
event creation. Check existing events before repeating an uncertain save.

**Calendar** opens the month in London time. Use the arrows to move between
months, tap the heading for a date picker or tap a day to view its events.
A dot marks a day with events. A partial result may omit events.
Use Link Outlook calendar to authorise calendar access independently of
email. Calendar access needs Microsoft application registration and the
existing redirect route. Core reads Home Assistant calendars and checks
their ability to create events. Only writable destinations offer creation.
Copying a timed event creates a separate entry with title and time after
review. Later changes and cancellations are independent. There is no
background sharing with household speakers or bulk import. On the
private Owner proxy serve /api/integrations/mobile/calendar alongside
/api/integrations/mobile/shopping, preserving query strings and POST.

**Open Jarvis updates** remains on the locked screen.
The classic interface is preserved in the source tree.
## Using the phone

1. Set a secure screen lock. Unlock Jarvis using a strong biometric or the
   device credential. Anyone able to unlock the device this way can use the
   owner tools. Use a personal phone.
2. **Passwords** works offline. Add a website link, username and password. Tap **View
   or edit** to reveal a password for 15 seconds, change it or delete it.
   Save and unlock again. The encrypted vault is local and excluded from
   backup and transfer. Keep a separate recovery copy of credentials.
   Clearing app data, uninstalling, losing the phone or resetting the screen
   lock can permanently lose access. There is no remote password recovery.
3. **Settings** in the top corner shows the current Core route. Unlock at
   home first. An existing valid credential is reused automatically.
   Forgetting a connection stops automatic use on this phone.
4. **Accounts** shows a tick when Core reports a working link. Google
   can be connected with a limited set of services. Outlook Mail and
   Outlook Calendar have independent sign-ins. Check again with the refresh
   icon if a service is unavailable. Core renews expiring access on demand.
   If a grant expires or is revoked, sign in at the provider when prompted.
   Review the requested permissions before granting consent. Unlock after
   returning from the browser. A grey Saved tick on a website means local storage only.
   Tap a saved site and use **Check saved details** to verify the encrypted
   record can be reopened. Sign in at the shop to check website access.
   The phone never sends these credentials to Core.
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
