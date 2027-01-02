package com.aaron.jarvisvoice;

import android.content.Intent;
import android.app.DatePickerDialog;
import android.app.TimePickerDialog;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.YearMonth;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.UUID;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.net.Uri;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.widget.ImageView;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.ComponentActivity;
import androidx.activity.OnBackPressedCallback;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import javax.crypto.Cipher;

/** Same app identity, foreground-only owner tools. No operation is dispatched from an intent. */
public class OwnerActivity extends ComponentActivity {
    private static final int INK = 0xfff3f6f5, MUTED = 0xffabb6b2, TEAL = 0xff95e8c6;
    private static final int PANEL = 0xff1d2121, PAPER = 0xff111414, RED = 0xff92343b;
    private static final int APPROVALS = 0, ACCOUNTS = 1, PASSWORDS = 2, SHOPPING = 3, CALENDAR = 4, SETTINGS = 5;
    private static final String[] TITLES = {"Approvals", "Accounts", "Passwords", "Shopping", "Calendar", "Settings"};
    private static final ZoneId LONDON = ZoneId.of("Europe/London");
    private LocalDate selected = LocalDate.now(LONDON);
    private LinearLayout shell, header, footer;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable timeout = this::lock;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private OwnerVault vault;
    private JSONObject data;
    private OwnerCore core;
    private String routeLabel = "";
    private boolean autoConnected;
    private boolean retried;
    private String connectionIssue = "";
    private CancellationSignal prompt;
    private volatile long generation;
    private ScrollView page;
    private LinearLayout content;
    private int tab;
    private boolean detail;
    private boolean foreground;
    private Uri invite;
    private DeliverySlot sharedSlot;
    private BasketReview sharedBasket;
    private String handBack; // Memory only. Never saved to the vault or instance state.
    private boolean receivedText;
    private Runnable afterResume;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        vault = new OwnerVault(this);
        page = new ScrollView(this);
        page.setFillViewport(true);
        page.setVerticalScrollBarEnabled(false);
        shell = new LinearLayout(this);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(PAPER);
        header = new LinearLayout(this);
        footer = new LinearLayout(this);
        shell.addView(header, -1, -2);
        shell.addView(page, new LinearLayout.LayoutParams(-1, 0, 1));
        shell.addView(footer, -1, -2);
        header.setGravity(android.view.Gravity.CENTER_VERTICAL);
        header.setPadding(dp(20), dp(4), dp(8), 0);
        android.graphics.drawable.LayerDrawable edge = new android.graphics.drawable.LayerDrawable(
                new android.graphics.drawable.Drawable[]{new android.graphics.drawable.ColorDrawable(0xff292e2d),
                        new android.graphics.drawable.ColorDrawable(PAPER)});
        edge.setLayerInset(1, 0, Math.max(1, dp(1)), 0, 0);
        footer.setBackground(edge);
        footer.setGravity(Gravity.CENTER_VERTICAL);
        footer.setPadding(dp(8), dp(8), dp(8), dp(8));
        shell.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        shell.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        shell.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(i.left, i.top, i.right, i.bottom);
            return insets;
        });
        setContentView(shell);
        android.view.WindowInsetsController bars = getWindow().getInsetsController();
        if (bars != null) bars.setSystemBarsAppearance(0,
                android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() {
                if (data == null) finish();
                else if (detail) show(tab);
                else lock();
            }
        });
        receive(getIntent());
        lock();
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        receive(intent);
        lock();
    }

    private void receive(Intent intent) {
        invite = null;
        sharedSlot = null;
        sharedBasket = null;
        receivedText = Intent.ACTION_SEND.equals(intent.getAction()) && "text/plain".equals(intent.getType());
        if (receivedText) {
            // Untrusted shares can only prefill a review. Never follow a link or retain the original text.
            tab = SHOPPING;
            setIntent(new Intent());
            try {
                CharSequence selectedText = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
                if (selectedText != null && selectedText.length() <= BasketReview.LIMIT) {
                    String raw = selectedText.toString();
                    sharedBasket = BasketReview.read(raw);
                    if (sharedBasket == null) sharedSlot = DeliverySlot.read(raw);
                }
            } catch (RuntimeException badShare) {
                sharedBasket = null;
                sharedSlot = null;
            }
            return;
        }
        if (!Intent.ACTION_VIEW.equals(intent.getAction())) return;
        tab = "jarvis://owner/shopping".equals(intent.getDataString()) ? SHOPPING : ACCOUNTS;
        // OAuth returns only select a tab. Pairing requires the existing device credential.
        if (OwnerPairing.isInvite(intent.getData())) {
            clearHandoff();
            invite = intent.getData();
        }
        setIntent(new Intent());
    }

    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        shell.setVisibility(View.VISIBLE);
        Runnable next = afterResume;
        afterResume = null;
        if (next != null) next.run();
    }

    @Override protected void onPause() {
        foreground = false;
        shell.setVisibility(View.INVISIBLE);
        if (prompt == null) lock();
        super.onPause();
    }

    @Override protected void onDestroy() {
        lock();
        clearHandoff();
        worker.shutdownNow();
        super.onDestroy();
    }

    @Override public void onUserInteraction() {
        super.onUserInteraction();
        if (data != null) resetTimer();
    }

    private void resetTimer() {
        main.removeCallbacks(timeout);
        main.postDelayed(timeout, 90_000);
    }

    private void lock() {
        generation++;
        main.removeCallbacks(timeout);
        if (prompt != null) prompt.cancel();
        prompt = null;
        afterResume = null;
        if (core != null) core.cancel();
        core = null;
        autoConnected = false;
        retried = false;
        routeLabel = "";
        connectionIssue = "";
        data = null;
        startPage("Jarvis", false);
        button(content, "Unlock Jarvis", TEAL, () -> authenticate("Unlock Jarvis",
                vault.prepareUnlock(), cipher -> {
                    data = vault.unlock(cipher);
                    resetTimer();
                    if (invite != null) {
                        reviewPairing();
                    }
                    else connect();
                }));
        if (invite != null) note(content, "Unlock to review a connection request.").setGravity(Gravity.CENTER);
        addAppActions();
    }

    protected void addAppActions() {
        addAppAction("Open Jarvis updates", () -> startActivity(new Intent(this, UpdatesActivity.class)));
    }

    protected final void addAppAction(String label, Runnable action) {
        Button b = button(content, label, data == null ? PAPER : INK, action::run);
        if (data == null) {
            b.setTextColor(MUTED);
            b.setTextSize(14);
        }
    }

    private interface Action { void run() throws Exception; }
    private interface Approved { void run(Cipher cipher) throws Exception; }
    private interface Load<T> { T run(OwnerCore client) throws Exception; }
    private interface Render<T> { void show(T item) throws Exception; }

    private void authenticate(String reason, Cipher cipher, Approved action) {
        if (prompt != null || !foreground) return;
        resetTimer();
        CancellationSignal signal = new CancellationSignal();
        prompt = signal;
        BiometricPrompt dialog = new BiometricPrompt.Builder(this)
                .setTitle(reason)
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG
                        | BiometricManager.Authenticators.DEVICE_CREDENTIAL)
                .build();
        BiometricPrompt.AuthenticationCallback callback = new BiometricPrompt.AuthenticationCallback() {
            @Override public void onAuthenticationError(int code, CharSequence error) {
                if (prompt != signal) return;
                lock();
                message("Unlock cancelled or unavailable. Check your phone screen lock.");
            }
            @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                if (prompt != signal) return;
                Runnable next = () -> {
                    if (prompt != signal) return;
                    prompt = null;
                    try {
                        if (cipher != null && result.getCryptoObject().getCipher() != cipher) {
                            throw new IllegalStateException();
                        }
                        resetTimer();
                        action.run(cipher);
                    } catch (Exception error) {
                        lock();
                        message("Could not verify the operation. Unlock and check the saved state.");
                    }
                };
                if (foreground) next.run();
                else afterResume = next;
            }
        };
        if (cipher == null) dialog.authenticate(signal, getMainExecutor(), callback);
        else dialog.authenticate(new BiometricPrompt.CryptoObject(cipher), signal, getMainExecutor(), callback);
    }

    private void save(JSONObject updated, String reason) throws Exception {
        authenticate(reason, vault.prepareSave(), cipher -> {
            vault.commit(cipher, updated);
            if (updated.optBoolean("ignoreLegacy") && !updated.has("mobile")) {
                OwnerDiscovery.hints(this).edit().clear().apply();
            }
            lock();
            message("Saved on this phone. Unlock to continue.");
        });
    }

    private void connect() {
        if (core != null) core.cancel();
        core = null;
        autoConnected = false;
        connectionIssue = "";
        String saved = data.optString("origin", "");
        String mobile = data.optString("mobile", "");
        // Never use a legacy IP or manual URL as a bearer destination.
        String trusted = OwnerRoute.supported(saved) ? saved : "";
        boolean legacy = !data.optBoolean("ignoreLegacy");
        if (data.optBoolean("ignoreLegacy") && mobile.isEmpty()) {
            show(tab);
            return;
        }
        startPage("Connecting", false);
        note(card(), "Finding your Core on home Wi-Fi or Tailscale…");
        long version = generation;
        worker.execute(() -> {
            String issue = "Could not verify Core. Check home Wi-Fi or connect Tailscale when away.";
            try {
                String key = mobile;
                if (legacy && (mobile.isEmpty() || (!saved.isEmpty() && trusted.isEmpty()))) {
                    try {
                        String previous = OwnerPairing.savedMobileToken(this);
                        if (previous.length() >= 32) key = previous;
                    } catch (Exception unavailable) {
                        // A retired Keystore entry must not prevent use of a valid vault credential.
                    }
                }
                if (key.length() >= 32) {
                    OwnerDiscovery found = discover(trusted, key, mobile, version);
                    main.post(() -> {
                        if (generation != version || !foreground) {
                            found.core.cancel();
                            return;
                        }
                        found.remember(this);
                        core = found.core;
                        autoConnected = true;
                        routeLabel = found.route.home ? "Connected · Home Wi-Fi" : "Connected · Tailscale";
                        show(tab);
                    });
                    return;
                }
                issue = "No saved mobile access on this phone. Set up the connection once.";
            } catch (Exception unavailable) {
                // No credentials or transport errors in the UI or logs.
            }
            String result = issue;
            main.post(() -> {
                if (generation != version || !foreground) return;
                connectionIssue = result;
                show(tab);
            });
        });
    }

    private OwnerDiscovery discover(String trusted, String key, String fallback, long version) throws Exception {
        try {
            return OwnerDiscovery.connect(getApplicationContext(), trusted, key, () -> generation == version);
        } catch (Exception error) {
            if (fallback.equals(key) || fallback.length() < 32 || generation != version) throw error;
            return OwnerDiscovery.connect(getApplicationContext(), trusted, fallback, () -> generation == version);
        }
    }

    private void show(int section) {
        tab = section;
        startPage(TITLES[tab], false);
        if (tab == PASSWORDS) {
            passwords();
            return;
        }
        if (tab == SHOPPING && receivedText) {
            receivedText = false;
            DeliverySlot slot = sharedSlot;
            BasketReview basket = sharedBasket;
            sharedSlot = null;
            sharedBasket = null;
            if (basket != null) {
                basketReview(basket);
                return;
            }
            if (core != null && slot != null) {
                chooseDelivery(slot);
                return;
            }
            message(slot == null ? "Share item names with £ prices or a date and time range."
                    : "Connect to Core to add a delivery.");
        }
        if (tab == SETTINGS || core == null) {
            LinearLayout box = card();
            title(box, "Jarvis Core");
            note(box, core != null ? routeLabel : connectionIssue.isEmpty()
                    ? "Connect to review requests and link accounts." : connectionIssue);
            if (core == null && !connectionIssue.isEmpty()) button(box, "Try again", TEAL, this::connect);
            button(box, core == null ? "Set up connection" : "Connection settings", TEAL, this::connection);
        }
        if (tab == SETTINGS) {
            button(content, "Reconnect automatically", INK, this::connect);
            addAppActions();
        } else if (tab == CALENDAR) {
            LocalDate day = selected;
            if (core != null) load("Checking calendars…", client -> client.month(day), this::calendar, false);
        } else if (tab == APPROVALS) {
            if (core != null) load("Checking requests…", OwnerCore::tasks, this::requests, false);
        } else if (tab == SHOPPING) {
            button(content, "Import basket", INK, this::importBasket);
            if (core != null) load("Checking lists…", OwnerCore::shopping, this::shopping, false);
        } else if (tab == ACCOUNTS && core != null) {
            accountList();
        }
        if (tab == ACCOUNTS || core == null) savedAccounts();
    }

    private <T> void load(String status, Load<T> work, Render<T> render, boolean decision) {
        long version = generation;
        OwnerCore client = core;
        TextView pending = note(content, status);
        if (status.isEmpty()) pending.setVisibility(View.GONE);
        worker.execute(() -> {
            try {
                if (version != generation) return;
                T result = work.run(client);
                main.post(() -> {
                    if (generation != version || !foreground) return;
                    pending.setVisibility(View.GONE);
                    retried = false;
                    try { render.show(result); }
                    catch (Exception failed) { problem(decision, false); }
                });
            } catch (Exception error) {
                main.post(() -> {
                    if (generation != version || !foreground) return;
                    pending.setVisibility(View.GONE);
                    // Only top-level GETs may switch routes and retry, once.
                    if (!decision && !detail && autoConnected && !retried
                            && error instanceof java.io.IOException) {
                        retried = true;
                        connect();
                    } else problem(decision, error instanceof OwnerCore.Changed);
                });
            }
        });
    }

    private void problem(boolean decision, boolean changed) {
        note(content, changed ? (tab == SHOPPING ? "The list changed or this item already exists. Refresh before editing."
                : tab == CALENDAR ? "This event already exists or the calendar is unavailable."
                : "The request changed or expired. No decision sent.")
                : decision ? "Outcome unknown. Check Core before trying again."
                : "Could not verify this with Core. Check Wi-Fi or Tailscale, then refresh.");
        button(content, "Refresh " + TITLES[tab], TEAL, () -> show(tab));
    }

    private void reviewPairing() {
        Uri incoming = invite;
        invite = null;
        startPage("Connect to Core", true);
        LinearLayout box = card();
        try {
            String saved = data.optString("mobile", "");
            if (saved.isBlank() && !data.optBoolean("ignoreLegacy")) saved = OwnerPairing.savedMobileToken(this);
            final String credential = saved;
            String address = OwnerPairing.verify(incoming.getQueryParameter("origin"),
                    incoming.getQueryParameter("proof"), credential);
            title(box, "Verified server");
            note(box, address);
            note(box, "Use this phone’s existing Jarvis mobile access for approvals, lists and accounts. Your saved passwords stay on the phone.");
            button(box, "Connect this phone", TEAL, () ->
                    save(copy().put("origin", address).put("mobile", credential), "Connect this phone?"));
            button(box, "Cancel", INK, () -> show(ACCOUNTS));
        } catch (Exception invalid) {
            note(box, "This link did not match a saved Jarvis mobile credential. No connection changed.");
            button(box, "Connection settings", INK, this::connection);
        }
    }

    // Keep the screen grant separate from the return proof. Both die with the activity.
    private Uri waitingScreen;
    private String pendingList;
    private long signInDeadline;
    private long handoffGeneration;

    private void clearHandoff() {
        handoffGeneration++;
        waitingScreen = null;
        handBack = null;
        pendingList = null;
        signInDeadline = 0;
    }

    private void beginSignIn(String requestedList) {
        clearHandoff();
        startPage("Tesco", true);
        signInDeadline = android.os.SystemClock.elapsedRealtime() + 600_000;
        long request = handoffGeneration;
        long screenVersion = generation;
        load("Preparing Tesco on Core…", client -> client.browser("start", "", (link, claim) ->
                main.post(() -> {
                    if (request != handoffGeneration || android.os.SystemClock.elapsedRealtime() >= signInDeadline) return;
                    waitingScreen = Uri.parse(link);
                    handBack = claim;
                    pendingList = requestedList;
                }), () -> screenVersion == generation), result -> {
            String state = result.optString("state");
            if (!"owner".equals(state)) {
                clearHandoff();
                note(content, "restricted".equals(state)
                        ? "Tesco access stopped. Don’t retry until the restriction has been reviewed."
                        : "The private browser isn’t ready. No basket changes were requested.");
                button(content, "Check status", INK, () -> show(SHOPPING));
                return;
            }
            if (request == handoffGeneration) signInPanel(state);
        }, true);
    }

    private void continueToTesco() {
        if (waitingScreen == null || handBack == null || core == null || data == null
                || !foreground || android.os.SystemClock.elapsedRealtime() >= signInDeadline) {
            clearHandoff();
            show(SHOPPING);
            return;
        }
        Intent tab = TescoTab.create(this, waitingScreen);
        if (tab == null) {
            message("A supported browser is required. Check Chrome or Samsung Internet.");
            return;
        }
        waitingScreen = null;
        lock();
        try {
            startActivity(tab);
        } catch (android.content.ActivityNotFoundException | SecurityException error) {
            pendingList = null;
            message("Couldn’t open the private tab. Unlock Jarvis to cancel sign-in.");
        }
    }

    private void signInPanel(String state) {
        if (signInDeadline != 0 && android.os.SystemClock.elapsedRealtime() >= signInDeadline)
            clearHandoff();
        if ("unavailable".equals(state) || "ready".equals(state)) {
            clearHandoff();
            return;
        }
        LinearLayout box = card();
        if ("owner".equals(state) && handBack != null && waitingScreen != null) {
            title(box, "Sign-in needed");
            note(box, "Your private Tesco screen is ready. Stay on Tailscale. Sign in on Tesco’s own page, return to Groceries, then close the tab.");
            note(box, "Never enter a Tesco password or code in Jarvis. Stop if you see a security challenge.");
            String proof = handBack;
            button(box, "Continue to Tesco", TEAL, this::continueToTesco);
            button(box, "Cancel sign-in", INK, () -> endControl("cancel",proof));
            return;
        }
        title(box, "Tesco sign-in");
        if ("idle".equals(state)) {
            clearHandoff();
            note(box, "You can sign in now or start from Order shopping below.");
            button(box, "Sign in at Tesco", TEAL, () -> beginSignIn(null));
        } else if ("owner".equals(state) && handBack != null) {
            String proof = handBack;
            note(box, "Continue only if you saw your signed-in Tesco Groceries page. Cancel if Tesco requested a security check.");
            if (pendingList == null) {
                note(box, "This closes your private screen. No items will be added.");
                button(box, "Hand back to Jarvis", TEAL, () -> endControl("release",proof));
            } else {
                note(box, "Jarvis will check the list again and add one of each match. You choose delivery and pay.");
                button(box, "Hand back & prepare basket", TEAL, () -> endControl("release",proof));
            }
            button(box, "Cancel sign-in", INK, () -> endControl("cancel",proof));
        } else {
            if (!"starting".equals(state)) clearHandoff();
            String message = switch (state) {
                case "starting" -> "Preparing your private screen…";
                case "checking" -> "Checking whether Tesco is signed in…";
                case "owner" -> "The original control window is still active. It expires automatically.";
                case "restricted" -> "The browser stopped for safety. Do not retry until this has been reviewed.";
                default -> "This sign-in session has ended.";
            };
            note(box, message);
            button(box, "Check status", INK, () -> show(SHOPPING));
        }
    }

    private void endControl(String action, String proof) {
        if (!proof.equals(handBack) || data == null || core == null) return;
        String order = "release".equals(action) ? pendingList : null;
        clearHandoff();
        startPage("Tesco", true);
        load("Closing your private screen…", c -> c.browser(action, proof), result -> {
            String state = result.optString("state");
            if (order != null && ("checking".equals(state) || "ready".equals(state))) {
                load("Checking Tesco and your list…", c -> c.ticketAfterSignIn(order), ticket -> {
                    if (ticket != null) prepareTesco(ticket);
                    else {
                        note(content, "Couldn’t verify the same list and sign-in. No items were added.");
                        button(content, "Review shopping", INK, () -> show(SHOPPING));
                    }
                }, false);
            } else if ("unavailable".equals(state)) {
                note(content, "Couldn’t verify the hand-back. Check the session before continuing.");
                button(content, "Check status", INK, () -> show(SHOPPING));
            } else show(SHOPPING);
        }, true);
    }

    private void reviewFood(FoodList reviewed, String ticket) throws Exception {
        startPage("Samsung Food", true);
        LinearLayout box = card();
        title(box, "Review your list");
        list(box, reviewed.items());
        boolean partner = ticket.matches("[0-9a-f]{48}");
        if (partner) {
            note(box, "Send these items to Samsung Food for matching. Choose Tesco if offered, then check quantities, prices and substitutions. You handle checkout.");
            button(box, "Send list for matching", TEAL, () -> {
                startPage("Samsung Food", true);
                load("Checking your list and requesting a match…", c -> c.foodLink(ticket), link -> {
                    if (link != null) open(Uri.parse(link));
                    else {
                        note(content, "No verified matching link. The list may have been shared. No order was placed.");
                        button(content, "Refresh shopping", INK, () -> show(SHOPPING));
                    }
                }, true);
            });
        } else {
            note(box, "Manual import · Automatic matching is unavailable. Copy these items to the system clipboard, then paste them together in Samsung Food.");
            note(box, "1. Tap + and create a recipe. Give it a name.\n2. Paste in Ingredients, review each line and save privately.\n3. Add to a shopping list. Choose Tesco if offered and check products and prices.");
            note(box, "Your keyboard may save clipboard history. Only copy items you’re happy to share. This won’t fill a basket or place an order.");
            button(box, "Copy list and open Samsung Food", TEAL, () -> {
                startPage("Samsung Food", true);
                load("Checking for changes…", OwnerCore::shopping, current -> {
                    if (!reviewed.matches(FoodList.read(current))) {
                        note(content, "The list changed or is unavailable. Nothing copied.");
                        button(content, "Refresh shopping", INK, () -> show(SHOPPING));
                        return;
                    }
                    android.content.ClipData clip = android.content.ClipData.newPlainText("Shopping", reviewed.text());
                    android.os.PersistableBundle flags = new android.os.PersistableBundle();
                    flags.putBoolean("android.content.extra.IS_SENSITIVE", true);
                    clip.getDescription().setExtras(flags);
                    getSystemService(android.content.ClipboardManager.class).setPrimaryClip(clip);
                    open(Uri.parse("https://app.samsungfood.com/"));
                }, false);
            });
        }
        button(box, "Back to shopping", INK, () -> show(SHOPPING));
    }

    private void shopping(JSONObject result) throws Exception {
        signInPanel(result.optString("browser","unavailable"));
        basketStatus(result.optJSONObject("basket"), result.optJSONArray("shared"));
        LinearLayout shared = card();
        title(shared, "Shopping list");
        JSONArray items = result.optJSONArray("shared");
        JSONArray ids = result.optJSONArray("ids");
        boolean editable = items != null && ids != null && ids.length() == items.length();
        if (items == null) note(shared, "The list is unavailable. Try refreshing later.");
        else {
            if (editable) {
                note(shared, "Shared with Assist · Tap an item to change it.");
                button(shared, "+  Add item", TEAL, () -> editItem("", ""));
            } else note(shared, "Read-only list");
            if (items.length() == 0) note(shared, "Nothing left on the shopping list.");
            else {
                JSONObject session = result.optJSONObject("basket");
                // Older paired sessions may supply a ticket without a browser field.
                // An explicit browser state always takes precedence over a stale ticket.
                boolean linked = (!result.has("browser") || "ready".equals(result.optString("browser")))
                        && editable && session != null && "idle".equals(session.optString("state"))
                        && session.optString("ticket").matches("[0-9a-f]{48}");
                if (linked) {
                    note(shared, "Tesco · Adds one of each match at the lowest comparable price found. You choose delivery and pay.");
                    // Core consumes this ticket only if the same item IDs and names are still current.
                    String ticket = session.getString("ticket");
                    button(shared, "Order shopping", TEAL, () -> prepareTesco(ticket));
                }
                if (!linked && "idle".equals(result.optString("browser")) &&
                        session != null && ("unlinked".equals(session.optString("state")) ||
                        "signin".equals(session.optString("state")))) {
                    String snapshot = OwnerCore.listKey(result);
                    if (snapshot != null) {
                        note(shared, "Tesco · Jarvis will ask you to sign in before preparing your basket.");
                        button(shared, "Order shopping", TEAL, () -> beginSignIn(snapshot));
                    }
                }
                if (!linked && "unavailable".equals(result.optString("browser","unavailable"))) {
                    note(shared, "The private browser is unavailable. You can still edit your list or add items yourself at Tesco.");
                }
                FoodList food = FoodList.read(result);
                if (food != null) {
                    String foodTicket = result.optString("foodTicket", "");
                    note(shared, foodTicket.matches("[0-9a-f]{48}")
                            ? "Samsung Food · Review items before sharing for matching."
                            : "Samsung Food · Copy the list for manual import.");
                    button(shared, "Shop with Samsung Food", INK, () -> reviewFood(food, foodTicket));
                }
                button(shared, "Shop manually", INK, () -> {
                    startPage("Order", true);
                    load("Refreshing your list…", OwnerCore::shopping, fresh -> {
                        JSONArray current = fresh.getJSONArray("shared");
                        if (!current.toString().equals(items.toString())) {
                            note(content, "Your list changed. Check the new items before continuing.");
                            button(content, "Refresh lists", TEAL, () -> show(SHOPPING));
                            return;
                        }
                        JSONObject now = fresh.optJSONObject("basket");
                        if (now == null || "unlinked".equals(now.optString("state")))
                            note(content, "No signed-in Jarvis session for Tesco. You can still shop manually.");
                        chooseRetailer(current);
                    }, false);
                });
                for (int i = 0; i < items.length(); i++) {
                    String value = items.getString(i);
                    String uid = editable ? ids.getString(i) : "";
                    if (uid.isEmpty()) note(shared, "•  " + value);
                    else {
                        Button row = button(shared, value, PANEL, () -> editItem(uid, value));
                        row.setGravity(android.view.Gravity.START | android.view.Gravity.CENTER_VERTICAL);
                        row.setTextSize(17);
                        row.setCompoundDrawablesWithIntrinsicBounds(0, 0, R.drawable.owner_edit, 0);
                        row.setContentDescription("Edit item · " + value);
                    }
                }
            }
        }
        button(content, "Add confirmed delivery", INK, () -> chooseDelivery(null));
        JSONObject tesco = result.optJSONObject("tesco");
        if (tesco != null) {
            LinearLayout retailer = card();
            title(retailer, "Tesco request");
            String state = tesco.getString("state");
            if ("waiting".equals(state)) note(retailer, "Waiting for your decision in the phone notification.");
            else if ("approved".equals(state)) note(retailer, "List approved. No order placed.");
            else throw new IllegalArgumentException();
            JSONArray proposed = tesco.getJSONArray("items");
            list(retailer, proposed);
            if ("approved".equals(state) && proposed.length() > 0) {
                note(retailer, "Add your items and finish checkout at Tesco.");
                button(retailer, "Open Tesco manually", TEAL, () -> continueShopping(proposed, true, true));
            }
        }
    }

    private void editItem(String uid, String previous) {
        boolean add = uid.isEmpty();
        startPage(add ? "New item" : "Edit item", true);
        LinearLayout box = card();
        EditText input = field(box, "Item and quantity", previous, false);
        button(box, add ? "Add to shared list" : "Save changes", TEAL, () -> {
            String name = input.getText().toString().trim();
            if (name.isEmpty() || name.length() > 160 || name.equals(previous)) {
                message("Enter a new item name up to 160 characters.");
                return;
            }
            change(add ? "add" : "rename", uid, previous, name, add ? "Add item?" : "Rename item?");
        });
        if (!add) {
            note(box, "These actions apply to “" + previous + "” on the shared list.");
            button(box, "Mark as bought", INK, () -> change("complete", uid, previous, "", "Mark item bought?"));
            button(box, "Remove item", RED, () -> change("remove", uid, previous, "", "Remove item?"));
        }
    }

    private void change(String operation, String uid, String previous, String name, String reason) {
        authenticate(reason, null, ignored -> {
            startPage("Shopping", false);
            load("Saving and checking the list…", c -> c.changeList(operation, uid, previous, name),
                    result -> {
                        note(content, "Core checked the updated list.");
                        shopping(result);
                    }, true);
        });
    }

    private static String pounds(int pence) {
        return String.format(java.util.Locale.UK, "£%d.%02d", pence / 100, pence % 100);
    }

    private void prepareTesco(String ticket) {
        startPage("Tesco", true);
        load("Starting basket…", client -> client.prepareBasket(ticket), response -> {
            title(content, "Checking Tesco");
            note(content, "You can close Jarvis. Reopen Shopping to check progress if you miss the notification.");
            button(content, "Check progress", INK, () -> show(SHOPPING));
        }, true);
    }

    private void basketStatus(JSONObject basket, JSONArray items) throws Exception {
        if (basket == null) return;
        String status = basket.optString("state");
        if (status.equals("idle") || status.equals("unlinked")) return;
        LinearLayout box = card();
        title(box, "Tesco basket");
        JSONArray products = basket.optJSONArray("products");
        int count = products == null ? 0 : products.length();
        int total = 0;
        boolean valid = count > 0 && count <= 10 && items != null && count == items.length();
        if (count <= 10) for (int i = 0; i < count; i++) {
            JSONObject product = products.getJSONObject(i);
            String name = product.getString("name");
            int price = product.getInt("pence");
            if (price <= 0 || price > 100000 || name.isBlank() || name.length() > 120) {
                valid = false;
                break;
            }
            total += price;
            note(box, name + " · " + pounds(price) + (product.optBoolean("clubcard") ? " · Clubcard" : ""));
        }
        if (status.equals("ready") && valid && total == basket.optInt("subtotal", -1)) {
            title(box, "Added items · " + pounds(total));
            note(box, "Check the final prices, delivery and payment on Tesco. Approval only opens your basket.");
            button(box, "Approve & open basket", TEAL, () -> {
                startPage("Tesco", true);
                load("Checking the latest list…", OwnerCore::shopping, fresh -> {
                    JSONObject now = fresh.optJSONObject("basket");
                    if (now == null || !"ready".equals(now.optString("state")) ||
                            !matchesReview(fresh, items, false) || now.optInt("subtotal", -1) != basket.optInt("subtotal") ||
                            !products.toString().equals(now.optString("products"))) {
                        note(content, "This review changed or expired. Check your basket before continuing.");
                        button(content, "Refresh shopping", TEAL, () -> show(SHOPPING));
                        return;
                    }
                    open(shopPage(true, true));
                }, false);
            });
            button(box, "Review later", INK, () -> lock());
        } else {
            String message = switch (status) {
                case "working" -> "Checking Tesco. You can leave the app and return to Shopping later.";
                case "restricted" -> "The browser stopped for safety. Do not retry until this has been reviewed.";
                case "changed" -> "The list, price or basket changed. Check the basket before continuing.";
                case "signin" -> "Jarvis could not verify the Tesco sign-in.";
                case "review" -> "Check the product names, pack sizes and current basket. Jarvis could not safely match everything.";
                default -> "The result is uncertain. Check the basket directly and do not repeat the request.";
            };
            note(box, message);
            if (!status.equals("working")) button(box, "Check basket on Tesco", INK, () -> open(shopPage(true, true)));
            button(box, "Refresh shopping", TEAL, () -> show(SHOPPING));
        }
        if ("unknown".equals(basket.optString("notification"))) note(box, "Notification delivery couldn’t be confirmed.");
    }

    private void chooseRetailer(JSONArray items) {
        LinearLayout box = card();
        title(box, "Shop manually");
        note(box, "Review your items, sign in and check out with the retailer. Jarvis won’t place an order.");
        button(box, "Tesco", INK, () -> retailer(items, true));
        button(box, "Amazon UK", INK, () -> retailer(items, false));
    }

    static Uri search(boolean tesco, String item) {
        return Uri.parse(tesco ? "https://www.tesco.com/groceries/en-GB/search" :
                "https://www.amazon.co.uk/s").buildUpon()
                .appendQueryParameter(tesco ? "query" : "k", item).build();
    }

    // Continue in the shopper's own browser. No copied text, saved links or credentials in the URI.
    static Uri shopPage(boolean tesco, boolean basket) {
        if (tesco) return Uri.parse(basket ? "https://www.tesco.com/groceries/en-GB/trolley"
                : "https://www.tesco.com/shop/en-GB");
        return Uri.parse(basket ? "https://www.amazon.co.uk/gp/cart/view.html" : Website.AMAZON);
    }

    static boolean matchesReview(JSONObject current, JSONArray reviewed, boolean proposal) {
        if (reviewed.length() == 0) return false;
        JSONObject source = proposal ? current.optJSONObject("tesco") : current;
        if (source == null || (proposal && !"approved".equals(source.optString("state")))) return false;
        JSONArray live = source.optJSONArray(proposal ? "items" : "shared");
        return live != null && reviewed.toString().equals(live.toString());
    }

    private void continueShopping(JSONArray reviewed, boolean tesco, boolean proposal) {
        startPage("Checking list", true);
        load("Checking the items with Core…", OwnerCore::shopping, fresh -> {
            if (!matchesReview(fresh, reviewed, proposal)) {
                note(content, "The list changed or expired. Review it again before opening the shop.");
                button(content, "Refresh shopping", TEAL, () -> show(SHOPPING));
                return;
            }
            open(shopPage(tesco, false));
        }, false);
    }

    private void retailer(JSONArray items, boolean tesco) throws Exception {
        String store = tesco ? "Tesco" : "Amazon UK";
        startPage(store, true);
        LinearLayout box = card();
        JSONObject saved = ShoppingEstimate.current(data, tesco, items);
        title(box, saved == null ? "Review your list" : saved.getString("summary"));
        if (saved != null) note(box, saved.getString("coverage"));
        note(box, "Search at " + store + ". Only the item you tap is shared. Share the basket text back to Jarvis to review prices.");
        button(box, "Import basket", INK, this::importBasket);
        for (int i = 0; i < items.length(); i++) {
            String item = items.getString(i);
            String price = saved == null ? "" : saved.getJSONArray("prices").getString(i);
            button(box, "Search · " + item + (price.isBlank() ? "" : " · £" + price), PANEL,
                    () -> open(search(tesco, item)));
        }
        LinearLayout checkout = card();
        title(checkout, "Continue at " + store);
        note(checkout, "Manual shopping opens the retailer. You add the items yourself.");
        button(checkout, "Open " + store + " manually", TEAL, () -> continueShopping(items, tesco, false));
        button(checkout, "Open basket", INK, () -> open(shopPage(tesco, true)));
        button(checkout, "Add confirmed delivery", INK, () -> delivery(store, null));
        button(content, saved == null ? "Optional manual estimate" : "Edit manual estimate", PAPER,
                () -> prices(items, tesco));
    }

    private void importBasket() {
        startPage("Import basket", true);
        LinearLayout box = card();
        title(box, "Read prices from text");
        note(box, "Copy the items and total from your basket. Paste them here or share selected text to Jarvis. Leave out personal and payment details.");
        EditText input = field(box, "Basket text", "", false);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setMinLines(4);
        input.setMaxLines(7);
        input.setHint("Milk  £1.50\nBread  £1.00\nTotal  £2.50");
        input.setHintTextColor(MUTED);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        button(box, "Review prices", TEAL, () -> {
            BasketReview review = BasketReview.read(input.getText().toString());
            if (review == null) {
                message("Paste a shorter selection with item names and £ prices, one item per line.");
                return;
            }
            input.setText("");
            basketReview(review);
        });
        note(box, "Read on this phone. Jarvis won’t save or send the basket text.");
    }

    private void basketReview(BasketReview review) {
        startPage("Basket review", true);
        LinearLayout summary = card();
        text(summary, "FROM COPIED TEXT", 12, MUTED, true);
        title(summary, review.totalLabel());
        note(summary, "Check the items, prices and delivery with the shop. This preview cannot submit an order.");
        if (review.skipped) note(summary, "Some lines were skipped. Check your original basket.");
        if (review.slot != null) {
            text(summary, "Delivery window", 15, TEAL, true);
            note(summary, format(review.slot.start) + " – " + format(review.slot.end));
        }
        LinearLayout lines = card();
        title(lines, "Prices found");
        for (String line : review.rows) note(lines, line);
        LinearLayout shop = card();
        title(shop, "Finish with the shop");
        note(shop, "Choose your retailer to open its basket. Add any missing products and check the final price and delivery before paying.");
        button(shop, "Open Tesco basket", TEAL, () -> open(shopPage(true, true)));
        button(shop, "Open Amazon UK basket", INK, () -> open(shopPage(false, true)));
        button(content, "Import another basket", INK, this::importBasket);
        if (core != null) {
            LinearLayout next = card();
            title(next, "After checkout");
            note(next, "Only add a delivery once the shop confirms the slot.");
            button(next, "Add confirmed delivery", TEAL, () -> chooseDelivery(review.slot));
        }
    }

    private void prices(JSONArray items, boolean tesco) throws Exception {
        startPage("Estimate cost", true);
        LinearLayout box = card();
        note(box, "Enter each line total in pounds, including quantities. Leave unknown costs blank.");
        JSONObject old = ShoppingEstimate.current(data, tesco, items);
        EditText[] fields = new EditText[items.length()];
        for (int i = 0; i < items.length(); i++) {
            fields[i] = amount(box, items.getString(i), old == null ? "" : old.getJSONArray("prices").getString(i));
        }
        EditText fee = amount(box, "Delivery and fees", old == null ? "" : old.getString("fee"));
        button(box, "Review estimate", TEAL, () -> {
            String[] values = new String[fields.length];
            for (int i = 0; i < fields.length; i++) values[i] = fields[i].getText().toString();
            JSONObject estimate;
            try {
                estimate = ShoppingEstimate.calculate(items, values, fee.getText().toString());
            } catch (IllegalArgumentException invalid) {
                message("Use pounds and up to two decimal places, for example 1.25.");
                return;
            }
            startPage("Your estimate", true);
            LinearLayout summary = card();
            title(summary, estimate.getString("summary"));
            note(summary, estimate.getString("coverage"));
            note(summary, "These prices are yours. Check the final amount with the shop. Saving replaces your previous estimate for this retailer.");
            button(summary, "Save estimate on phone", TEAL, () ->
                    saveLocal(copy().put(ShoppingEstimate.key(tesco), estimate), "Save estimate?",
                            () -> retailer(items, tesco)));
        });
    }

    private EditText amount(LinearLayout box, String name, String value) {
        EditText input = field(box, name, value, false);
        input.setHint("£");
        input.setHintTextColor(MUTED);
        input.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        return input;
    }

    private void chooseDelivery(DeliverySlot slot) {
        startPage("Confirmed delivery", true);
        LinearLayout box = card();
        if (slot != null) note(box, format(slot.start) + " – " + format(slot.end));
        note(box, "Use a confirmed order. This records the delivery in your calendar and cannot book or change a slot.");
        for (String name : new String[]{"Tesco", "Amazon UK", "Other"}) {
            button(box, name, INK, () -> delivery(name, slot));
        }
    }

    private void delivery(String store, DeliverySlot shared) throws Exception {
        if (shared != null) {
            chooseDestination(store, shared);
            return;
        }
        startPage("Delivery slot", true);
        LinearLayout box = card();
        title(box, store + " delivery");
        note(box, "Paste just the confirmed date and time range, including the year. Use UK time.");
        EditText input = field(box, "Date and time", "", false);
        input.setHint("15 January 2027, 10:00 – 11:00");
        input.setHintTextColor(MUTED);
        button(box, "Review delivery", TEAL, () -> {
            DeliverySlot slot = DeliverySlot.read(input.getText().toString());
            if (slot == null) {
                message("Enter one complete date and time range or choose them below.");
                return;
            }
            chooseDestination(store, slot);
        });
        button(box, "Choose date and times", INK, () -> pickDelivery(store));
    }

    private void pickDelivery(String store) {
        long current = generation;
        LocalDate today = LocalDate.now(LONDON);
        new DatePickerDialog(this, (view, y, m, d) -> {
            if (!foreground || current != generation) return;
            LocalDate date = LocalDate.of(y, m + 1, d);
            TimePickerDialog start = new TimePickerDialog(this, (clock, hour, minute) -> {
                if (!foreground || current != generation) return;
                TimePickerDialog end = new TimePickerDialog(this, (v, h, min) -> {
                    if (!foreground || current != generation) return;
                    try {
                        chooseDestination(store, new DeliverySlot(date,
                                java.time.LocalTime.of(hour, minute), java.time.LocalTime.of(h, min)));
                    } catch (IllegalArgumentException invalid) {
                        message("Choose a valid start and later end on the same day in London.");
                    }
                }, Math.min(hour + 1, 23), minute, true);
                end.setTitle("Delivery ends");
                end.show();
            }, 10, 0, true);
            start.setTitle("Delivery starts");
            start.show();
        }, today.getYear(), today.getMonthValue() - 1, today.getDayOfMonth()).show();
    }

    private void chooseDestination(String store, DeliverySlot slot) {
        if (!slot.end.isAfter(ZonedDateTime.now(LONDON))) {
            message("This delivery window is in the past. Check the confirmation.");
            return;
        }
        startPage("Review delivery", true);
        LinearLayout box = card();
        String title = store.equals("Other") ? "Shopping delivery" : store + " delivery";
        title(box, title);
        note(box, format(slot.start) + " – " + format(slot.end));
        note(box, "Check the time against your order confirmation. Choose where to save it.");
        load("Checking calendars…", client -> client.agenda(slot.start.toLocalDate()), view -> {
            JSONArray sources = view.getJSONArray("sources");
            boolean writable = false;
            for (int i = 0; i < sources.length(); i++) {
                JSONObject dest = sources.getJSONObject(i);
                if (!dest.getBoolean("writable")) continue;
                writable = true;
                button(box, dest.getString("name") + ("outlook".equals(dest.getString("id"))
                        ? " · Personal" : " · Household"), INK, () -> reviewEvent(dest, title, slot.start, slot.end));
            }
            if (!writable) note(box, "No writable calendar is available. Check Outlook in Accounts.");
        }, false);
    }

    private void open(Uri uri) {
        lock();
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (android.content.ActivityNotFoundException unavailable) {
            message("No browser is available.");
        }
    }

    private void linkCalendar(LinearLayout box) {
        button(box, "Link Outlook calendar", INK, () -> authorise("microsoft", "Outlook Calendar", true));
    }

    private static String format(ZonedDateTime z) {
        return DateTimeFormatter.ofPattern("d MMM yyyy · HH:mm z", Locale.UK).format(z);
    }

    private void select(LocalDate day) {
        selected = day;
        show(CALENDAR);
    }

    private void calendar(JSONObject view) throws Exception {
        LocalDate day = LocalDate.parse(view.getString("day"));
        renderMonth(view, day);
    }

    static boolean overlaps(JSONObject event, LocalDate day) throws Exception {
        ZonedDateTime start = parse(event, "start");
        ZonedDateTime end = parse(event, "end");
        if (start.isEqual(end)) return start.toLocalDate().equals(day);
        return start.isBefore(day.plusDays(1).atStartOfDay(LONDON))
                && end.isAfter(day.atStartOfDay(LONDON));
    }

    private void renderMonth(JSONObject view, LocalDate day) throws Exception {
        selected = day;
        JSONArray sources = view.getJSONArray("sources");
        JSONArray all = view.getJSONArray("events");
        JSONArray events = new JSONArray();
        YearMonth month = YearMonth.from(day);
        boolean completeWindow = month.toString().equals(view.optString("month"));
        java.util.Map<LocalDate, Integer> counts = new java.util.HashMap<>();
        for (int i = 0; i < all.length(); i++) {
            JSONObject event = all.getJSONObject(i);
            if (overlaps(event, day)) events.put(event);
            LocalDate from = parse(event, "start").toLocalDate();
            LocalDate until = parse(event, "end").toLocalDate();
            LocalDate first = month.atDay(1);
            for (LocalDate d = from.isBefore(first) ? first : from;
                    !d.isAfter(until) && !d.isAfter(month.atEndOfMonth()); d = d.plusDays(1)) {
                if (overlaps(event, d)) counts.merge(d, 1, Integer::sum);
            }
        }
        LinearLayout controls = card();
        controls.setPadding(dp(6), dp(6), dp(6), dp(8));
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        controls.addView(bar, -1, -2);
        for (int offset : new int[]{-1, 0, 1}) {
            Button b;
            if (offset == 0) {
                String label = DateTimeFormatter.ofPattern("MMMM yyyy", Locale.UK).format(day);
                b = button(bar, label, PANEL, () -> {
                    long current = generation;
                    new DatePickerDialog(this, (v, y, m, d) -> {
                        if (generation == current && foreground) select(LocalDate.of(y, m + 1, d));
                    }, day.getYear(), day.getMonthValue() - 1, day.getDayOfMonth()).show();
                });
                b.setTextSize(18);
                b.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            } else {
                b = button(bar, offset < 0 ? "‹" : "›", PANEL, () -> select(month.plusMonths(offset).atDay(1)));
                b.setContentDescription(offset < 0 ? "Previous month" : "Next month");
                b.setTextSize(26);
                b.setLayoutParams(new LinearLayout.LayoutParams(dp(48), dp(48)));
            }
            b.setPadding(0, 0, 0, 0);
        }
        LinearLayout weekdays = new LinearLayout(this);
        controls.addView(weekdays, -1, -2);
        for (String name : new String[]{"M", "T", "W", "T", "F", "S", "S"}) {
            TextView label = text(weekdays, name, 12, MUTED, true);
            label.setGravity(Gravity.CENTER);
            label.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
        }
        LocalDate today = LocalDate.now(LONDON);
        int leading = month.atDay(1).getDayOfWeek().getValue() - 1;
        for (int week = 0; week * 7 < leading + month.lengthOfMonth(); week++) {
            LinearLayout line = new LinearLayout(this);
            controls.addView(line, -1, -2);
            for (int j = 0; j < 7; j++) {
                int number = week * 7 + j + 1 - leading;
                LinearLayout.LayoutParams slot = new LinearLayout.LayoutParams(0, dp(44), 1);
                slot.setMargins(dp(1), dp(1), dp(1), dp(1));
                if (number < 1 || number > month.lengthOfMonth()) {
                    line.addView(new View(this), slot);
                    continue;
                }
                LocalDate date = month.atDay(number);
                boolean active = date.equals(day);
                int count = counts.getOrDefault(date, 0);
                Button cell = button(line, Integer.toString(number), active ? TEAL : PANEL, () -> {
                    if (active) return;
                    if (!completeWindow) select(date);
                    else {
                        startPage("Calendar", false);
                        renderMonth(view, date);
                    }
                });
                cell.setPadding(0, dp(3), 0, dp(3));
                cell.setSelected(active);
                cell.setIncludeFontPadding(false);
                cell.setAutoSizeTextTypeUniformWithConfiguration(dp(12), dp(17), 1,
                        android.util.TypedValue.COMPLEX_UNIT_PX);
                int tint = active ? PAPER : date.equals(today) ? TEAL : INK;
                cell.setTextColor(tint);
                GradientDrawable marker = round(count > 0 ? (active ? PAPER : TEAL) : 0, 3);
                marker.setSize(dp(5), dp(5));
                cell.setCompoundDrawablesWithIntrinsicBounds(null, null, null, marker);
                cell.setCompoundDrawablePadding(dp(2));
                String description = date.format(DateTimeFormatter.ofPattern("EEEE d MMMM yyyy", Locale.UK));
                cell.setContentDescription(description + (today.equals(date) ? ", today" : "")
                        + (count > 0 ? ", " + count + (count == 1 ? " event" : " events") : ""));
                cell.setLayoutParams(slot);
            }
        }
        if (!completeWindow) note(content, "Only the selected day is loaded.");
        boolean partial = false;
        for (int i = 0; i < sources.length(); i++) {
            JSONObject s = sources.getJSONObject(i);
            partial |= s.optBoolean("partial") || (!s.optBoolean("readable") && s.optBoolean("linked", true));
        }
        if (partial) note(content, "Some events may be missing. Check calendar connections below.");
        LinearLayout caption = new LinearLayout(this);
        caption.setGravity(Gravity.CENTER_VERTICAL);
        content.addView(caption, -1, -2);
        TextView dayTitle = text(caption, day.format(DateTimeFormatter.ofPattern("EEE d MMM", Locale.UK)), 20, INK, true);
        dayTitle.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
        Button now = button(caption, "Today", PAPER, () -> select(LocalDate.now(LONDON)));
        now.setTextColor(TEAL);
        boolean writable = false;
        java.util.Map<String,String> names = new java.util.HashMap<>();
        for (int i = 0; i < sources.length(); i++) {
            JSONObject src = sources.getJSONObject(i);
            names.put(src.getString("id"), src.getString("name"));
            writable |= src.getBoolean("writable");
        }
        if (writable) button(controls, "+  Add event", TEAL, () -> destinations(sources, null, day));
        if (events.length() == 0) note(content, "No events returned for this day.");
        for (int i = 0; i < events.length(); i++) {
            JSONObject e = events.getJSONObject(i);
            LinearLayout row = card();
            String source = e.getString("source");
            text(row, names.get(source), 14, TEAL, true);
            title(row, e.getString("title"));
            if (e.getBoolean("all_day")) note(row, "All day");
            else {
                ZonedDateTime start = parse(e, "start"), end = parse(e, "end");
                DateTimeFormatter clock = DateTimeFormatter.ofPattern("HH:mm", Locale.UK);
                note(row, start.toLocalDate().equals(day) && end.toLocalDate().equals(day)
                        && start.getOffset().equals(end.getOffset())
                        ? clock.format(start) + " – " + clock.format(end) + " · London"
                        : format(start) + " – " + format(end));
                for (int j = 0; j < sources.length(); j++) {
                    JSONObject dest = sources.getJSONObject(j);
                    if (dest.getBoolean("writable") && !dest.getString("id").equals(source)) {
                        button(row, "Copy to another calendar", INK, () -> destinations(sources, e, day));
                        break;
                    }
                }
            }
        }
        LinearLayout box = card();
        title(box, "Calendars");
        for (int i = 0; i < sources.length(); i++) {
            JSONObject s = sources.getJSONObject(i);
            boolean outlook = "outlook".equals(s.getString("id"));
            String status = s.optBoolean("partial") ? "Some events missing" : s.getBoolean("writable")
                    ? "Connected" : s.getBoolean("readable") ? "Read only" :
                    outlook && !s.optBoolean("linked") ? "Not linked" : "Unavailable";
            note(box, s.getString("name") + " · " + status);
            if (outlook && Boolean.FALSE.equals(s.opt("linked"))) linkCalendar(box);
        }
    }

    private static ZonedDateTime parse(JSONObject event, String key) throws Exception {
        return ZonedDateTime.parse(event.getString(key)).withZoneSameInstant(LONDON);
    }

    private void destinations(JSONArray sources, JSONObject event, LocalDate day) throws Exception {
        startPage("Choose calendar", true);
        note(content, "Only the selected calendar will change. Copies are independent and won’t track later edits.");
        for (int i = 0; i < sources.length(); i++) {
            JSONObject s = sources.getJSONObject(i);
            if (!s.getBoolean("writable") || (event != null && s.getString("id").equals(event.getString("source")))) continue;
            button(content, s.getString("name") + ("outlook".equals(s.getString("id")) ? " · Personal" : " · Household"),
                    INK, () -> {
                        if (event == null) compose(s, day);
                        else reviewEvent(s, event.getString("title"), parse(event, "start"), parse(event, "end"));
                    });
        }
    }

    static ZonedDateTime londonTime(LocalDateTime input) {
        if (LONDON.getRules().getValidOffsets(input).size() != 1) throw new IllegalArgumentException();
        return input.atZone(LONDON);
    }

    private void compose(JSONObject target, LocalDate day) throws Exception {
        startPage("New event", true);
        LinearLayout box = card();
        title(box, target.getString("name") + " · " + day);
        EditText name = field(box, "Title", "", false);
        EditText minutes = field(box, "Duration in minutes", "60", false);
        minutes.setInputType(InputType.TYPE_CLASS_NUMBER);
        button(box, "Choose start time", TEAL, () -> {
            int duration;
            try { duration = Integer.parseInt(minutes.getText().toString()); }
            catch (NumberFormatException invalid) { message("Enter a duration in minutes."); return; }
            String value = name.getText().toString().trim();
            if (duration < 1 || duration > 10080 || value.isBlank() || value.length() > 160) {
                message("Enter a short title and a duration of 1 minute to 7 days.");
                return;
            }
            long current = generation;
            new TimePickerDialog(this, (v, h, m) -> {
                if (generation != current || !foreground) return;
                try {
                    ZonedDateTime start = londonTime(day.atTime(h, m));
                    reviewEvent(target, value, start, start.plusMinutes(duration));
                } catch (Exception invalid) { message("Choose a valid, unambiguous London time."); }
            }, 9, 0, true).show();
        });
    }

    private void reviewEvent(JSONObject target, String title, ZonedDateTime start, ZonedDateTime end) throws Exception {
        String destination = target.getString("id");
        if (title.length() > 160 || end.isAfter(start.plusHours(168))) {
            message("Use a shorter event or title.");
            return;
        }
        startPage("Review event", true);
        LinearLayout box = card();
        title(box, title);
        note(box, format(start) + " – " + format(end));
        note(box, "Destination · " + target.getString("name") + " (" + destination + ")");
        if (!destination.equals("outlook")) note(box, "The household may see this title and time.");
        JSONObject request = new JSONObject().put("title", title).put("destination", destination)
                .put("start", start.toOffsetDateTime().toString()).put("end", end.toOffsetDateTime().toString())
                .put("request_id", UUID.randomUUID().toString());
        button(box, "Save event", TEAL, () -> authenticate("Save this event?", null, ignored -> {
            tab = CALENDAR;
            selected = start.toLocalDate();
            startPage("Calendar", false);
            load("Checking the saved event…", c -> c.createEvent(request), result -> {
                message("Saved and checked in your calendar.");
                select(LocalDate.parse(result.getString("day")));
            }, true);
        }));
    }

    private void list(LinearLayout box, JSONArray items) throws Exception {
        note(box, items.length() == 1 ? "1 item" : items.length() + " items");
        for (int i = 0; i < items.length(); i++) note(box, "•  " + items.getString(i));
    }

    private void connection() {
        startPage("Connect to Core", true);
        LinearLayout box = card();
        note(box, "Automatic connection uses saved mobile access after you unlock. Only enter a trusted HTTPS address and mobile token for manual setup.");
        if (data.optBoolean("ignoreLegacy") && !data.has("mobile")) {
            button(box, "Use saved mobile access", TEAL, () ->
                    save(copy().put("ignoreLegacy", false), "Use this phone’s previous mobile access?"));
        }
        EditText address = field(box, "Private Core HTTPS address", OwnerDiscovery.hint(data.optString("origin")), false);
        EditText mobile = field(box, "Mobile access token", "", true);
        button(box, "Save connection", TEAL, () -> {
            String url = address.getText().toString().trim();
            String key = mobile.getText().toString().trim();
            try { if (!OwnerRoute.supported(url) || key.length() < 32) throw new IllegalArgumentException(); new OwnerCore(url, key); }
            catch (IllegalArgumentException error) {
                message("Use the private .ts.net HTTPS address on port 18811 and a valid mobile token.");
                return;
            }
            save(copy().put("origin", url).put("mobile", key), "Trust " + OwnerCore.origin(url).host());
        });
        if (core != null || data.has("origin") || !connectionIssue.isEmpty()) button(box, "Forget connection on this phone", RED, () -> {
            JSONObject updated = copy();
            updated.remove("origin");
            updated.remove("mobile");
            updated.put("ignoreLegacy", true);
            save(updated, "Forget Core connection?");
        });
    }

    private void requests(JSONArray values) throws Exception {
        if (values.length() == 0) {
            LinearLayout empty = card();
            empty.setGravity(Gravity.CENTER_HORIZONTAL);
            empty.setPadding(dp(20), dp(32), dp(20), dp(32));
            glyph(empty, R.drawable.owner_approve, 40, TEAL);
            text(empty, "All caught up", 20, INK, true).setGravity(Gravity.CENTER);
            note(empty, "No requests need your approval.").setGravity(Gravity.CENTER);
        }
        for (int i = 0; i < values.length(); i++) {
            JSONObject task = values.getJSONObject(i);
            String id = task.getString("task_id");
            LinearLayout box = card();
            title(box, task.getString("title"));
            String summary = OwnerCore.text(task, "summary");
            note(box, summary.isBlank() ? OwnerCore.step(task) : summary);
            button(box, "Review request", TEAL, () -> {
                startPage("Review request", true);
                load("Checking current details…", client -> client.task(id), this::review, false);
            });
        }
    }

    private void review(JSONObject task) throws Exception {
        LinearLayout box = card();
        title(box, task.getString("title"));
        String previous = "";
        for (String text : new String[]{OwnerCore.text(task, "summary"), OwnerCore.text(task, "current_step"),
                OwnerCore.step(task), OwnerCore.text(task, "waiting_reason")}) {
            if (!text.isBlank() && !previous.equals(text)) note(box, text);
            previous = text;
        }
        JSONArray steps = task.optJSONArray("planned_steps");
        if (steps != null && steps.length() > 0) {
            title(box, "Plan");
            for (int i = 0; i < steps.length(); i++) {
                JSONObject step = steps.getJSONObject(i);
                note(box, (i + 1) + ". " + OwnerCore.text(step, "title") + " · "
                        + OwnerCore.text(step, "status").replace('_', ' '));
            }
        }
        boolean accept = OwnerCore.eligible(task, true);
        boolean decline = OwnerCore.eligible(task, false);
        if (!accept && !decline) {
            note(box, "This request needs its original approval route.");
            return;
        }
        note(box, "Accepting can let Core act immediately or resume a plan. Only decide if the full request is clear.");
        if (accept) button(box, "Accept request", TEAL, () -> decide(task, true));
        if (decline) button(box, "Decline request", RED, () -> decide(task, false));
    }

    private void decide(JSONObject task, boolean accept) {
        authenticate(accept ? "Accept this request?" : "Decline this request?", null, ignored -> {
            startPage("Decision", true);
            long current = generation;
            load("Rechecking request…",
                    client -> client.decide(task, accept, () -> current == generation), result -> {
                title(content, "Core replied");
                note(content, "Task status · " + result);
                note(content, "Check the final result before assuming the action took place.");
            }, true);
        });
    }

    private void accountList() {
        LinearLayout services = card();
        services.setVisibility(View.GONE);
        load("Checking connections…", OwnerCore::providers, values -> {
            services.setVisibility(View.VISIBLE);
            renderAccounts(services, values);
            LinearLayout outlook = new LinearLayout(this);
            outlook.setOrientation(LinearLayout.VERTICAL);
            services.addView(outlook, -1, -2);
            note(outlook, "Checking Outlook Calendar…");
            // The calendar has a separate grant. Never infer it from mail or a callback URL.
            load("", OwnerCore::calendarStatus, status -> {
                outlook.removeAllViews();
                calendarAccount(outlook, status);
            }, false);
        }, false);
    }

    private void renderAccounts(LinearLayout box, JSONArray values) throws Exception {
        for (String id : new String[]{"google", "microsoft"}) {
            JSONObject raw = null;
            for (int i = 0; i < values.length(); i++) {
                JSONObject v = values.getJSONObject(i);
                if (id.equals(v.optString("provider_id"))) raw = v;
            }
            boolean google = "google".equals(id);
            String name = google ? "Google" : "Outlook Mail";
            int icon = google ? R.drawable.owner_google : R.drawable.owner_mail;
            if (raw == null) {
                accountRow(box, name, icon, false, "Unavailable");
                continue;
            }
            IntegrationProvider provider = IntegrationProvider.fromJson(raw);
            JSONObject account = raw.optJSONObject("account");
            boolean reconnect = "Reconnect required".equals(provider.state)
                    || (account != null && account.optBoolean("reauthorization_required"));
            boolean ready = provider.connected && provider.healthy && !reconnect;
            boolean link = !ready && (reconnect || "Not connected".equals(provider.state))
                    && (provider.canConnect || provider.canReconnect);
            accountRow(box, name, icon, ready, link ? "" : "Unavailable");
            if (link) button(box, (reconnect ? "Reconnect " : "Connect ") + name, INK,
                    () -> authorise(provider.id, name, false));
        }
    }

    private void calendarAccount(LinearLayout box, JSONObject status) {
        boolean ready = status.optBoolean("linked") && status.optBoolean("readable");
        boolean link = Boolean.FALSE.equals(status.opt("linked")) && !status.optBoolean("readable");
        accountRow(box, "Outlook Calendar", R.drawable.owner_calendar, ready, link ? "" : "Unavailable");
        if (link) linkCalendar(box);
    }

    private void accountRow(LinearLayout box, String name, int icon, boolean connected, String problem) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(60));
        box.addView(row, -1, -2);
        ImageView service = glyph(row, icon, 24, INK);
        ((LinearLayout.LayoutParams) service.getLayoutParams()).setMarginEnd(dp(12));
        TextView label = text(row, name, 16, INK, false);
        label.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
        if (connected) {
            ImageView tick = glyph(row, R.drawable.owner_tick, 24, TEAL);
            tick.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
            tick.setContentDescription(name + " connected");
        } else if (!problem.isEmpty()) {
            TextView issue = text(row, problem, 13, MUTED, false);
            issue.setMaxWidth(dp(100));
        }
    }

    private void authorise(String provider, String name, boolean calendar) {
        // Consent details are shown when linking, never in the everyday account list.
        startPage("Connect " + name, true);
        LinearLayout details = card();
        note(details, calendar ? "Allow calendar access and automatic renewal. Private events stay out of household calendars unless you copy them."
                : "google".equals(provider) ? "Allow Jarvis to read Gmail, calendars and contacts. Review the Google consent screen."
                : "Allow Jarvis to read, edit and send mail. Review the Microsoft consent screen.");
        button(details, "Continue to " + ("google".equals(provider) ? "Google" : "Microsoft"), TEAL,
                () -> authenticate("Link " + name + "?", null, ignored -> {
                    startPage("Connecting account", true);
                    load("Preparing sign-in…", c -> c.start(provider, calendar),
                            url -> open(Uri.parse(url)), true);
                }));
    }

    private void savedAccounts() {
        TextView local = text(content, "On this phone", 15, MUTED, true);
        local.setPadding(0, dp(24), 0, 0);
        LinearLayout vaultBox = card();
        if (tab == ACCOUNTS) {
            JSONArray entries = data.optJSONArray("entries");
            for (int i = 0; entries != null && i < entries.length(); i++) {
                JSONObject row = entries.optJSONObject(i);
                if (row == null) continue;
                int index = i;
                LinearLayout line = new LinearLayout(this);
                line.setGravity(Gravity.CENTER_VERTICAL);
                vaultBox.addView(line, -1, -2);
                String label = row.optString("site");
                Button site = button(line, label, PANEL, () -> edit(index));
                site.setContentDescription(label + " · View or edit saved login");
                site.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                site.setPadding(0, dp(8), dp(4), dp(8));
                site.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
                text(line, "Saved  ", 14, MUTED, false);
                ImageView tick = glyph(line, R.drawable.owner_tick, 22, MUTED);
                tick.setContentDescription(label + " saved on phone");
                tick.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
            }
            if (entries != null && entries.length() > 0)
                note(vaultBox, "Saved logins are encrypted here. Sign in on the website to check access.");
            button(vaultBox, "+  Add website", TEAL, () -> edit(-1));
            button(vaultBox, "Add retailer account", INK, () -> {
                startPage("Add retailer", true);
                note(content, "Store sign-in details on this phone. You sign in at the shop.");
                button(content, "Tesco", INK, () -> edit(-1, Website.TESCO));
                button(content, "Amazon UK", INK, () -> edit(-1, Website.AMAZON));
                button(content, "Other retailer", INK, () -> edit(-1));
            });
        }
        button(vaultBox, "Passwords", INK, () -> show(PASSWORDS));
    }

    private void saveLocal(JSONObject updated, String reason, Action done) throws Exception {
        authenticate(reason, vault.prepareSave(), cipher -> {
            // Commit rereads the encrypted file and rejects conflicting or incomplete writes.
            vault.commit(cipher, updated);
            data = updated;
            done.run();
        });
    }

    private void checkSaved(int index, JSONObject row) throws Exception {
        authenticate("Check encrypted login?", vault.prepareCheck(), cipher -> {
            JSONObject fresh = vault.unlock(cipher);
            JSONObject item = fresh.getJSONArray("entries").getJSONObject(index);
            if (!item.toString().equals(row.toString())) {
                lock();
                message("The saved details changed. Unlock again.");
                return;
            }
            message("Saved details reopened on this phone. Website sign-in is separate.");
        });
    }

    private JSONObject copy() throws Exception {
        return new JSONObject(data.toString());
    }

    private void passwords() {
        note(content, "Private to this phone. Core and Assist cannot use these passwords. Keep a separate copy. Uninstalling, clearing data or resetting the screen lock can lose access.");
        button(content, "Add a password", TEAL, () -> edit(-1));
        JSONArray entries = data.optJSONArray("entries");
        for (int i = 0; i < entries.length(); i++) {
            JSONObject row = entries.optJSONObject(i);
            int index = i;
            LinearLayout box = card();
            title(box, row.optString("site"));
            note(box, row.optString("user"));
            button(box, "View or edit", INK, () -> edit(index));
        }
    }

    private void edit(int index) throws Exception {
        edit(index, "");
    }

    private void edit(int index, String siteName) throws Exception {
        boolean add = index < 0;
        JSONObject row = add ? new JSONObject() : data.getJSONArray("entries").getJSONObject(index);
        startPage(add ? "Add website" : "Saved login", true);
        LinearLayout box = card();
        String original = add ? siteName : Website.legacyLink(row);
        EditText site = field(box, "Website link", original, false);
        site.setHint("https://www.example.com/");
        site.setHintTextColor(MUTED);
        site.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        if (!add && original.isBlank()) note(box, "Saved service · " + row.optString("site"));
        EditText user = field(box, "Username or email", row.optString("user"), false);
        EditText password = field(box, add ? "Password" : "New password · leave empty to keep", "", true);
        if (!add) {
            button(box, "Check saved details", INK, () -> checkSaved(index, row));
            if (!original.isBlank()) button(box, "Open " + Website.title(original), INK,
                    () -> open(Uri.parse(Website.link(original))));
        }
        if (!add) button(box, "Show saved password", INK, () ->
                authenticate("Show this password?", null, ignored -> {
                    startPage("Saved password", true);
                    LinearLayout secret = card();
                    title(secret, row.getString("site"));
                    note(secret, row.getString("user"));
                    TextView visible = note(secret, row.getString("password"));
                    visible.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                    button(secret, "Hide password", INK, () -> show(PASSWORDS));
                    long version = generation;
                    main.postDelayed(() -> { if (generation == version) show(PASSWORDS); }, 15_000);
                }));
        button(box, "Save password", TEAL, () -> {
            String name = site.getText().toString().trim();
            String login = user.getText().toString().trim();
            String secret = password.getText().toString();
            if (secret.isEmpty()) secret = row.optString("password");
            boolean legacy = !add && original.isEmpty() && name.isEmpty();
            if ((!legacy && name.isEmpty()) || login.isEmpty() || secret.isEmpty()) {
                message("Enter the website link, username and password.");
                return;
            }
            JSONObject updated = copy();
            JSONArray entries = updated.getJSONArray("entries");
            try {
                if (legacy) entries.getJSONObject(index).put("user", login).put("password", secret);
                else Website.put(entries, index, name, login, secret);
            } catch (IllegalArgumentException invalid) {
                message("duplicate".equals(invalid.getMessage()) ? "Already saved. Tap the existing login to edit it."
                        : "Enter an HTTPS website without a sign-in code, query or fragment.");
                return;
            }
            saveLocal(updated, "Save login on this phone?", () -> {
                show(ACCOUNTS);
                message("Login saved on this phone.");
            });
        });
        if (!add) button(box, "Delete from this phone", RED, () -> {
            JSONObject updated = copy();
            updated.getJSONArray("entries").remove(index);
            saveLocal(updated, "Delete this saved password?", () -> show(ACCOUNTS));
        });
    }

    private void startPage(String heading, boolean nested) {
        generation++;
        detail = nested;
        boolean locked = data == null;
        boolean connecting = !locked && core == null && heading.equals("Connecting");
        header.removeAllViews();
        footer.removeAllViews();
        header.setVisibility(locked ? View.GONE : View.VISIBLE);
        footer.setVisibility(locked || connecting ? View.GONE : View.VISIBLE);
        page.removeAllViews();
        LinearLayout frame = new LinearLayout(this);
        frame.setOrientation(LinearLayout.VERTICAL);
        frame.setGravity(locked || connecting ? Gravity.CENTER : Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        page.addView(frame, -1, -2);
        content = new LinearLayout(this) {
            @Override protected void onMeasure(int width, int height) {
                int size = Math.min(View.MeasureSpec.getSize(width), dp(locked ? 400 : 600));
                super.onMeasure(View.MeasureSpec.makeMeasureSpec(size, View.MeasureSpec.EXACTLY), height);
            }
        };
        content.setOrientation(LinearLayout.VERTICAL);
        frame.addView(content, -1, -2);
        int gutter = dp(locked ? 32 : 20);
        content.setPadding(gutter, dp(12), gutter, dp(locked ? 12 : 32));
        if (locked) {
            content.setGravity(Gravity.CENTER_HORIZONTAL);
            ImageView mark = glyph(content, R.drawable.owner_mark, 104, TEAL);
            mark.setPadding(dp(24), dp(24), dp(24), dp(24));
            mark.setBackground(round(0xff1a2b28, 52));
            TextView brand = text(content, heading, 38, INK, true);
            brand.setPadding(0, dp(20), 0, dp(4));
            brand.setGravity(Gravity.CENTER);
            brand.setLetterSpacing(-0.04f);
            TextView sub = text(content, "Unlock with your phone to continue", 15, MUTED, false);
            sub.setGravity(Gravity.CENTER);
            sub.setPadding(0, 0, 0, dp(24));
        } else {
            glyph(header, R.drawable.owner_mark, 26, TEAL);
            TextView brand = text(header, "Jarvis", 20, INK, true);
            brand.setPadding(dp(8), 0, 0, 0);
            brand.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            Button secure = button(header, "Lock", PAPER, this::lock);
            secure.setTextSize(14);
            secure.setLayoutParams(new LinearLayout.LayoutParams(-2, -2));
            Button settings = button(header, "", PAPER, () -> show(SETTINGS));
            icon(settings, R.drawable.owner_settings, tab == SETTINGS ? TEAL : INK);
            settings.setContentDescription("Settings");
            settings.setLayoutParams(new LinearLayout.LayoutParams(dp(48), dp(48)));
            if (nested) {
                Button back = button(content, "‹   Back to " + TITLES[tab], PAPER, () -> show(tab));
                back.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                back.setPadding(0, 0, 0, 0);
            }
            if (!connecting) navigation();
            LinearLayout headingRow = new LinearLayout(this);
            headingRow.setGravity(Gravity.CENTER_VERTICAL);
            content.addView(headingRow, -1, -2);
            TextView title = text(headingRow, heading, 30, INK, true);
            title.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            if (core != null && !nested && tab != SETTINGS && tab != PASSWORDS) {
                Button refresh = button(headingRow, "", PAPER, () -> show(tab));
                refresh.setContentDescription("Refresh " + TITLES[tab]);
                refresh.setTooltipText(refresh.getContentDescription());
                icon(refresh, R.drawable.owner_refresh, MUTED);
                LinearLayout.LayoutParams slot = new LinearLayout.LayoutParams(dp(48), dp(48));
                slot.setMarginEnd(-dp(12));
                refresh.setLayoutParams(slot);
            }
            title.setLetterSpacing(-0.035f);
            title.setAccessibilityHeading(true);
        }
        page.scrollTo(0, 0);
    }

    private void navigation() {
        int[] tabs = {APPROVALS, SHOPPING, CALENDAR, ACCOUNTS};
        int[] icons = {R.drawable.owner_approve, R.drawable.owner_bag,
                R.drawable.owner_calendar, R.drawable.owner_user};
        for (int i = 0; i < tabs.length; i++) {
            int target = tabs[i];
            boolean active = target == tab || target == ACCOUNTS && tab == PASSWORDS;
            Button b = button(footer, TITLES[target], active ? 0xff1d302b : PAPER, () -> show(target));
            b.setSelected(active);
            b.setMinWidth(0);
            b.setMinimumWidth(0);
            b.setAllCaps(false);
            b.setTextSize(12);
            b.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
            b.setMaxLines(1);
            b.setAutoSizeTextTypeUniformWithConfiguration(dp(9), dp(14), 1, android.util.TypedValue.COMPLEX_UNIT_PX);
            b.setTooltipText(TITLES[target]);
            b.setPadding(dp(1), dp(8), dp(1), dp(8));
            b.setTextColor(active ? TEAL : MUTED);
            icon(b, icons[i], active ? TEAL : MUTED);
            LinearLayout.LayoutParams slot = new LinearLayout.LayoutParams(0, dp(64), 1);
            slot.setMarginStart(dp(2));
            slot.setMarginEnd(dp(2));
            b.setLayoutParams(slot);
        }
    }

    private ImageView glyph(LinearLayout parent, int icon, int size, int tint) {
        ImageView image = new ImageView(this);
        image.setImageResource(icon);
        image.setColorFilter(tint);
        image.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        parent.addView(image, dp(size), dp(size));
        return image;
    }

    private void icon(Button button, int id, int colour) {
        android.graphics.drawable.Drawable d = getDrawable(id).mutate();
        d.setTint(colour);
        button.setCompoundDrawablesWithIntrinsicBounds(null, d, null, null);
        button.setCompoundDrawablePadding(dp(4));
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private GradientDrawable round(int colour, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(colour);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private LinearLayout card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackground(round(PANEL, 20));
        box.setPadding(dp(16), dp(8), dp(16), dp(16));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.setMargins(0, dp(16), 0, 0);
        content.addView(box, params);
        return box;
    }

    private TextView text(LinearLayout box, String value, int size, int colour, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(colour);
        if (bold) view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0, dp(6), 0, dp(6));
        view.setIncludeFontPadding(false);
        view.setSaveEnabled(false);
        box.addView(view);
        return view;
    }

    private void title(LinearLayout box, String value) { text(box, value, 20, INK, true); }
    private TextView note(LinearLayout box, String value) { return text(box, value, 16, MUTED, false); }

    private EditText field(LinearLayout box, String label, String value, boolean secret) {
        TextView caption = note(box, label);
        EditText input = new EditText(this);
        input.setId(View.generateViewId());
        caption.setLabelFor(input.getId());
        input.setTextColor(INK);
        input.setBackgroundTintList(android.content.res.ColorStateList.valueOf(TEAL));
        input.setSaveEnabled(false);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                | (secret ? InputType.TYPE_TEXT_VARIATION_PASSWORD : 0));
        input.setImeOptions(EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING | EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        input.setFilterTouchesWhenObscured(true);
        input.setText(value);
        box.addView(input, -1, -2);
        return input;
    }

    private Button button(LinearLayout box, String label, int colour, Action action) {
        Button b = new Button(this);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(colour == TEAL ? PAPER : INK);
        b.setLetterSpacing(0);
        b.setTextSize(16);
        b.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        b.setStateListAnimator(null);
        b.setBackgroundTintList(null);
        int radius = data == null ? 28 : 16;
        b.setBackground(new android.graphics.drawable.RippleDrawable(
                android.content.res.ColorStateList.valueOf(colour == TEAL ? 0x30000000 : 0x22ffffff),
                round(colour == INK ? 0xff303636 : colour, radius), null));
        b.setPadding(dp(12), dp(12), dp(12), dp(12));
        b.setMinHeight(data == null && colour == TEAL ? dp(56) : dp(48));
        b.setFilterTouchesWhenObscured(true);
        long version = generation;
        b.setOnClickListener(v -> {
            if (version != generation || prompt != null || !foreground) return;
            try { action.run(); }
            catch (Exception error) {
                lock();
                message("Could not open secure storage. Check the phone screen lock.");
            }
        });
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                box.getOrientation() == LinearLayout.HORIZONTAL ? -2 : -1, -2);
        params.topMargin = dp(8);
        box.addView(b, params);
        return b;
    }

    private void message(String text) { Toast.makeText(this, text, Toast.LENGTH_LONG).show(); }
}
