package com.aaron.jarvisvoice;

import android.content.Intent;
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
    private static final int INK = 0xff112a37, MUTED = 0xff425d68, TEAL = 0xff00695e;
    private static final int WHITE = 0xffffffff, PAPER = 0xfff1f5f6, RED = 0xff993132;
    private static final int APPROVALS = 0, ACCOUNTS = 1, PASSWORDS = 2, SHOPPING = 3;
    private static final String[] TITLES = {"Approvals", "Accounts", "Passwords", "Shopping"};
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
    private Runnable afterResume;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        vault = new OwnerVault(this);
        page = new ScrollView(this);
        page.setBackgroundColor(PAPER);
        page.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        page.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        page.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(i.left, i.top, i.right, i.bottom);
            return insets;
        });
        setContentView(page);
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
        if (!Intent.ACTION_VIEW.equals(intent.getAction())) return;
        tab = ACCOUNTS;
        // OAuth returns only select a tab. Pairing requires the existing device credential.
        if (OwnerPairing.isInvite(intent.getData())) invite = intent.getData();
        setIntent(new Intent());
    }

    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        page.setVisibility(View.VISIBLE);
        Runnable next = afterResume;
        afterResume = null;
        if (next != null) next.run();
    }

    @Override protected void onPause() {
        foreground = false;
        page.setVisibility(View.INVISIBLE);
        if (prompt == null) lock();
        super.onPause();
    }

    @Override protected void onDestroy() {
        lock();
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
        LinearLayout card = card();
        title(card, "Owner access");
        note(card, "Review approvals and shopping lists, link accounts and manage passwords.");
        button(card, "Unlock Jarvis", TEAL, () -> authenticate("Unlock Jarvis",
                vault.prepareUnlock(), cipher -> {
                    data = vault.unlock(cipher);
                    resetTimer();
                    if (invite != null) {
                        if (data.has("origin")) {
                            routeLabel = data.getString("origin");
                            core = new OwnerCore(routeLabel, data.getString("mobile"));
                        }
                        reviewPairing();
                    }
                    else connect();
                }));
        if (invite != null) note(content, "Unlock to review a connection request.");
        addAppActions();
    }

    protected void addAppActions() {
        addAppAction("Open Jarvis updates", () -> startActivity(new Intent(this, UpdatesActivity.class)));
    }

    protected final void addAppAction(String label, Runnable action) {
        button(content, label, INK, action::run);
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
        if (!saved.isEmpty() && !OwnerRoute.supported(saved)) {
            core = new OwnerCore(saved, mobile);
            routeLabel = saved;
            show(tab);
            return;
        }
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
                String key = mobile.isEmpty() ? OwnerPairing.savedMobileToken(this) : mobile;
                if (key.length() >= 32) {
                    OwnerDiscovery found = OwnerDiscovery.connect(getApplicationContext(), saved,
                            key, () -> generation == version);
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

    private void show(int section) {
        tab = section;
        startPage(TITLES[tab], false);
        if (tab == PASSWORDS) {
            passwords();
            return;
        }
        if (tab == ACCOUNTS || core == null) {
            LinearLayout box = card();
            title(box, "Jarvis Core");
            note(box, core != null ? routeLabel : connectionIssue.isEmpty()
                    ? "Connect to review requests and link accounts." : connectionIssue);
            if (core == null && !connectionIssue.isEmpty()) button(box, "Try again", TEAL, this::connect);
            button(box, core == null ? "Set up connection" : "Connection settings", TEAL, this::connection);
        }
        if (tab == APPROVALS) {
            if (core != null) load("Checking requests…", OwnerCore::tasks, this::requests, false);
        } else if (tab == SHOPPING) {
            if (core != null) load("Checking lists…", OwnerCore::shopping, this::shopping, false);
        } else if (core != null) {
            load("Checking connected accounts…", OwnerCore::providers, this::accounts, false);
        }
    }

    private <T> void load(String status, Load<T> work, Render<T> render, boolean decision) {
        long version = generation;
        OwnerCore client = core;
        TextView pending = note(content, status);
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
        note(content, changed ? "The request changed or expired. No decision sent."
                : decision ? "Outcome unknown. Check Core before trying again."
                : "Could not verify this with Core. Check the address, access and connection.");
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

    private void shopping(JSONObject result) throws Exception {
        LinearLayout shared = card();
        title(shared, "Shopping list");
        JSONArray items = result.optJSONArray("shared");
        if (items == null) note(shared, "The list is unavailable. Try refreshing later.");
        else if (items.length() == 0) note(shared, "Nothing left on the shopping list.");
        else list(shared, items);
        LinearLayout retailer = card();
        title(retailer, "Tesco");
        JSONObject tesco = result.optJSONObject("tesco");
        if (tesco == null) note(retailer, "No active Tesco list.");
        else {
            String state = tesco.getString("state");
            if ("waiting".equals(state)) note(retailer, "Waiting for your decision in the phone notification.");
            else if ("approved".equals(state)) note(retailer, "List approved. No order placed.");
            else throw new IllegalArgumentException();
            list(retailer, tesco.getJSONArray("items"));
        }
        note(content, "Read-only snapshot. Refresh to check for changes.");
        button(content, "Refresh lists", INK, () -> show(SHOPPING));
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
        EditText address = field(box, "Core HTTPS address", data.optString("origin"), false);
        EditText mobile = field(box, "Mobile access token", "", true);
        button(box, "Save connection", TEAL, () -> {
            String url = address.getText().toString().trim();
            String key = mobile.getText().toString().trim();
            try { new OwnerCore(url, key); }
            catch (IllegalArgumentException error) {
                message("Enter an HTTPS origin without a path and a valid mobile token.");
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
        if (values.length() == 0) note(content, "No waiting requests returned by Core.");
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
        button(content, "Refresh requests", INK, () -> show(APPROVALS));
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

    private void accounts(JSONArray values) throws Exception {
        boolean any = false;
        for (int i = 0; i < values.length(); i++) {
            IntegrationProvider provider = IntegrationProvider.fromJson(values.getJSONObject(i));
            boolean google = "google".equals(provider.id);
            if (!google && !"microsoft".equals(provider.id)) continue;
            any = true;
            LinearLayout box = card();
            String name = google ? "Google" : "Microsoft";
            title(box, name);
            note(box, provider.state + (provider.accountEmail.isBlank() ? "" : " · " + provider.accountEmail));
            if (!provider.grantedCapabilities.isEmpty()) note(box, String.join(", ", provider.grantedCapabilities));
            if (!provider.canConnect && !provider.canReconnect) continue;
            note(box, google ? "Requests read access to Gmail, Calendar and Contacts. Review the consent screen."
                    : "Core requests offline access and permission to read, edit and send mail. Review these permissions before connecting.");
            button(box, (provider.canReconnect ? "Reconnect " : "Connect ") + name, TEAL, () ->
                    authenticate("Link " + name + " to Core?", null, ignored -> {
                        startPage("Connect " + name, true);
                        load("Preparing secure sign-in…", client -> client.start(provider.id), url -> {
                            lock();
                            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))
                                    .addCategory(Intent.CATEGORY_BROWSABLE));
                        }, false);
                    }));
        }
        if (!any) note(content, "Core returned no supported account providers.");
        button(content, "Refresh accounts", INK, () -> show(ACCOUNTS));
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
        boolean add = index < 0;
        JSONObject row = add ? new JSONObject() : data.getJSONArray("entries").getJSONObject(index);
        startPage(add ? "Add a password" : "Saved password", true);
        LinearLayout box = card();
        EditText site = field(box, "Website or service", row.optString("site"), false);
        EditText user = field(box, "Username or email", row.optString("user"), false);
        EditText password = field(box, add ? "Password" : "New password · leave empty to keep", "", true);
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
            if (name.isEmpty() || login.isEmpty() || secret.isEmpty()) {
                message("Enter the service, username and password.");
                return;
            }
            JSONObject updated = copy();
            JSONArray entries = updated.getJSONArray("entries");
            entries.put(add ? entries.length() : index, new JSONObject().put("site", name)
                    .put("user", login).put("password", secret));
            save(updated, "Save password on this phone?");
        });
        if (!add) button(box, "Delete from this phone", RED, () -> {
            JSONObject updated = copy();
            updated.getJSONArray("entries").remove(index);
            save(updated, "Delete this saved password?");
        });
    }

    private void startPage(String heading, boolean nested) {
        generation++;
        detail = nested;
        page.removeAllViews();
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(18), dp(16), dp(18), dp(32));
        page.addView(content);
        if (data != null) {
            LinearLayout bar = new LinearLayout(this);
            content.addView(bar);
            TextView label = text(bar, "JARVIS   /   OWNER", 13, TEAL, true);
            label.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
            button(bar, "Lock", INK, this::lock);
            if (nested) button(content, "Back to " + TITLES[tab], INK, () -> show(tab));
            else {
                LinearLayout tabs = null;
                for (int i = 0; i < TITLES.length; i++) {
                    if (i % 2 == 0) {
                        tabs = new LinearLayout(this);
                        content.addView(tabs);
                    }
                    int target = i;
                    Button b = button(tabs, TITLES[i], tab == i ? TEAL : INK, () -> show(target));
                    b.setSelected(tab == i);
                    b.setTextSize(14);
                    LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -2, 1);
                    params.setMargins(dp(2), dp(6), dp(2), 0);
                    b.setLayoutParams(params);
                }
            }
        }
        text(content, heading, 32, INK, true);
        page.scrollTo(0, 0);
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private GradientDrawable shape(int colour) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(colour);
        shape.setCornerRadius(dp(14));
        return shape;
    }

    private LinearLayout card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackground(shape(WHITE));
        box.setPadding(dp(16), dp(10), dp(16), dp(16));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.setMargins(0, dp(14), 0, dp(4));
        content.addView(box, params);
        return box;
    }

    private TextView text(LinearLayout box, String value, int size, int colour, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(colour);
        if (bold) view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0, dp(8), 0, dp(4));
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
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(WHITE);
        b.setBackground(shape(colour));
        b.setPadding(dp(6), dp(10), dp(6), dp(10));
        b.setMinHeight(dp(50));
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
        params.topMargin = dp(10);
        box.addView(b, params);
        return b;
    }

    private void message(String text) { Toast.makeText(this, text, Toast.LENGTH_LONG).show(); }
}
