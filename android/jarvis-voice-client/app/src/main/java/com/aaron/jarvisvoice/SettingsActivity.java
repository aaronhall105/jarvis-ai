package com.aaron.jarvisvoice;

import android.app.Activity;
import android.app.Dialog;
import android.app.role.RoleManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import java.util.List;

public final class SettingsActivity extends androidx.activity.ComponentActivity {
    static final String INTEGRATIONS_SECTION_TAG = "settings_integrations_section";
    static final String INTEGRATIONS_CONTENT_TAG = "settings_integrations_content";
    static final String INTEGRATIONS_BUTTON_TAG = "settings_integrations_open";

    private static final int BLACK = JarvisUi.BLACK;
    private static final int MID = JarvisUi.MID;
    private static final int LINE = JarvisUi.LINE;
    private static final int SOFT = JarvisUi.SOFT;
    private static final int WHITE = JarvisUi.WHITE;
    private static final int REQUEST_ASSISTANT_ROLE = 1810;
    private static final int REQUEST_WAKE_PERMISSION = 1811;

    private SecureStore store;
    private TextView saveStatus;
    private String savedForm;
    private boolean loadingForm;

    private TextView assistantStatus;
    private TextView wakeEngineStatus;
    private TextView voiceFoundationStatus;

    private Spinner conversationMode;
    private Spinner voice;
    private Spinner responsiveness;
    private Spinner wakeSensitivity;

    private Switch keepOpen;
    private Switch standardAutoListen;
    private Switch wakeEnabled;
    private Switch dedicatedWake;
    private Switch backgroundConversations;
    private Switch startWithVoice;
    private Switch assistantWakeAlways;
    private Switch assistantOverlay;
    private Switch assistantStartVoice;

    private EditText wakePhrase;
    private EditText coreUrl;
    private EditText remoteCoreUrl;
    private EditText mobileToken;
    private EditText userName;
    private EditText homeAssistantUrl;
    private EditText homeAssistantToken;
    private EditText pipeline;
    private EditText developerUrl;
    private EditText developerToken;
    private EditText remoteDeveloperUrl;
    private Spinner developerWorkspace;

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        store = new SecureStore(this);
        configureWindow();
        setContentView(buildContent());
        applySystemBarAppearance();
        loadSettings();
        watchChanges();
        getOnBackPressedDispatcher().addCallback(this, new androidx.activity.OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() { leaveSettings(SettingsActivity.this::finish); }
        });
    }

    @Override protected void onStart() {
        super.onStart();
        AppVisibility.activityStarted();
    }

    @Override protected void onStop() {
        AppVisibility.activityStopped();
        super.onStop();
    }

    private void configureWindow() {
        Window window = getWindow();
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        window.setNavigationBarDividerColor(Color.TRANSPARENT);
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
    }

    private void applySystemBarAppearance() {
        View decorView = getWindow().getDecorView();
        decorView.post(() -> {
            WindowInsetsController controller = decorView.getWindowInsetsController();
            if (controller == null) return;
            int appearance =
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            controller.setSystemBarsAppearance(appearance, appearance);
        });
    }

    private View buildContent() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(WHITE);
        page.setPadding(dp(16), dp(8), dp(16), dp(30));

        page.addView(buildHeader(), matchWrap(0, dp(20)));

        page.addView(expandableSection("Voice and conversation",
            "Voice, response mode and follow-up behaviour.", buildVoiceCard(), true), matchWrap(0, dp(12)));
        page.addView(expandableSection("Wake word and background",
            "Offline detector and closed-chat behaviour.", buildWakeCard(), false), matchWrap(0, dp(12)));
        LinearLayout assistantContent = new LinearLayout(this); assistantContent.setOrientation(LinearLayout.VERTICAL);
        assistantContent.addView(buildAssistantCard(), matchWrap(0, dp(8))); assistantContent.addView(buildBehaviourCard(), matchWrap());
        page.addView(expandableSection("Assistant and overlay",
            "Side button, overlay and background conversation.", assistantContent, false), matchWrap(0, dp(12)));
        LinearLayout connectionContent = new LinearLayout(this); connectionContent.setOrientation(LinearLayout.VERTICAL);
        connectionContent.addView(buildCoreCard(), matchWrap(0, dp(8))); connectionContent.addView(buildHomeAssistantCard(), matchWrap());
        page.addView(expandableSection("Connections",
            "Local and secure remote Core routes plus Home Assistant.", connectionContent, false), matchWrap(0, dp(12)));
        page.addView(buildIntegrationsSection(), matchWrap(0, dp(12)));
        page.addView(expandableSection("Advanced tools",
            "Secure Codex sessions on the Jarvis Ubuntu PC.", buildDeveloperCard(), false), matchWrap(0, dp(12)));
        page.addView(expandableSection("Updates",
            "Secure releases and rollback information.", buildUpdatesCard(), false), matchWrap(0, dp(12)));
        page.addView(expandableSection("Diagnostics",
            "Connection, microphone, wake and latency checks.", buildVoiceFoundationCard(), false), matchWrap(0, dp(24)));

        Button save = primaryButton("Save changes");
        save.setOnClickListener(view -> saveSettings());
        LinearLayout footer = new LinearLayout(this);
        footer.setOrientation(LinearLayout.VERTICAL);
        footer.setPadding(dp(16), dp(8), dp(16), dp(8));
        saveStatus = text("No unsaved changes", 14, MID);
        saveStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        footer.addView(saveStatus, matchWrap(0, dp(4)));
        footer.addView(save, matchWrap());

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.addView(page, new ScrollView.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(WHITE);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1f));
        root.addView(footer, matchWrap());
        LinearLayout navigation = JarvisAppShell.navigation(this, JarvisAppShell.Destination.SETTINGS,
            () -> openDestination(HomeActivity.class), () -> openDestination(MainActivity.class),
            () -> openDestination(TasksActivity.class), () -> { });
        root.addView(navigation, matchWrap());
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
            Insets ime = insets.getInsets(WindowInsets.Type.ime());
            page.setPadding(dp(16) + bars.left, dp(8) + bars.top, dp(16) + bars.right, dp(16));
            boolean typing = ime.bottom > bars.bottom;
            navigation.setVisibility(typing ? View.GONE : View.VISIBLE);
            footer.setPadding(dp(16) + bars.left, dp(8), dp(16) + bars.right, dp(8) + (typing ? ime.bottom : 0));
            navigation.setPadding(dp(16) + bars.left, 0, dp(16) + bars.right, bars.bottom);
            return insets;
        });
        root.requestApplyInsets();
        return root;
    }

    private void openDestination(Class<? extends Activity> destination) {
        leaveSettings(() -> {
            startActivity(new Intent(this, destination).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
            finish();
        });
    }

    private void leaveSettings(Runnable leave) {
        if (savedForm == null || savedForm.equals(formState())) { leave.run(); return; }
        new android.app.AlertDialog.Builder(this).setTitle("Unsaved changes")
            .setMessage("Save your changes before leaving, or discard them.")
            .setNegativeButton("Keep editing", null)
            .setPositiveButton("Discard changes", (dialog, which) -> leave.run()).show();
    }

    private java.util.List<View> formControls() {
        return java.util.List.of(conversationMode, voice, responsiveness, wakeSensitivity,
            keepOpen, standardAutoListen, wakeEnabled, dedicatedWake, backgroundConversations,
            startWithVoice, assistantWakeAlways, assistantOverlay, assistantStartVoice,
            wakePhrase, coreUrl, remoteCoreUrl, mobileToken, userName, homeAssistantUrl,
            homeAssistantToken, pipeline, developerUrl, developerToken, remoteDeveloperUrl, developerWorkspace);
    }

    /** Only compares in-memory form values; credentials are never persisted or logged here. */
    private String formState() {
        java.util.ArrayList<String> values = new java.util.ArrayList<>();
        for (View control : formControls()) {
            if (control instanceof EditText) values.add(((EditText) control).getText().toString());
            else if (control instanceof Switch) values.add(Boolean.toString(((Switch) control).isChecked()));
            else values.add(Integer.toString(((Spinner) control).getSelectedItemPosition()));
        }
        return new org.json.JSONArray(values).toString();
    }

    private void updateSaveStatus() {
        if (loadingForm || savedForm == null || saveStatus == null) return;
        saveStatus.setText(savedForm.equals(formState()) ? "No unsaved changes" : "Unsaved changes · Tap Save changes");
    }

    private void watchChanges() {
        for (View control : formControls()) {
            if (control instanceof EditText) ((EditText) control).addTextChangedListener(new android.text.TextWatcher() {
                public void beforeTextChanged(CharSequence text, int start, int count, int after) { }
                public void onTextChanged(CharSequence text, int start, int before, int count) { updateSaveStatus(); }
                public void afterTextChanged(android.text.Editable text) { }
            });
            else if (control instanceof Switch) ((Switch) control).setOnCheckedChangeListener((button, checked) -> {
                if (control == dedicatedWake) updateWakeControls();
                updateSaveStatus();
            });
            else ((Spinner) control).setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
                public void onItemSelected(android.widget.AdapterView<?> parent, View view, int position, long id) { updateSaveStatus(); }
                public void onNothingSelected(android.widget.AdapterView<?> parent) { updateSaveStatus(); }
            });
        }
    }

    private View buildUpdatesCard() {
        LinearLayout card = card();
        TextView version = note("Current version: " + JarvisVersion.RELEASE);
        card.addView(version, matchWrap(0, dp(12)));
        Button updates = primaryButton("Open Jarvis updates");
        updates.setOnClickListener(view -> startActivity(new Intent(this, UpdatesActivity.class)));
        card.addView(updates, matchWrap());
        return card;
    }

    private View buildIntegrationsSection() {
        LinearLayout content = card();
        content.setTag(INTEGRATIONS_CONTENT_TAG);

        Button integrations = secondaryButton("Open integrations & accounts");
        integrations.setTag(INTEGRATIONS_BUTTON_TAG);
        integrations.setOnClickListener(view ->
            startActivity(new Intent(this, IntegrationsActivity.class))
        );
        content.addView(integrations, matchWrap());

        View section = expandableSection(
            "Integrations",
            "Google, email, calendar, contacts and external services.",
            content,
            false
        );
        section.setTag(INTEGRATIONS_SECTION_TAG);
        return section;
    }

    private View buildHeader() {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);

        ImageButton back = iconButton(R.drawable.ic_back, "Back");
        back.setOnClickListener(view -> leaveSettings(this::finish));
        row.addView(back, new LinearLayout.LayoutParams(dp(48), dp(48)));

        LinearLayout titleBlock = new LinearLayout(this);
        titleBlock.setOrientation(LinearLayout.VERTICAL);
        titleBlock.setPadding(dp(12), 0, 0, 0);
        TextView title = text("Settings", 25, BLACK);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        titleBlock.addView(title, matchWrap());
        TextView subtitle = text("Jarvis Android assistant", 13, MID);
        subtitle.setPadding(0, dp(2), 0, 0);
        titleBlock.addView(subtitle, matchWrap());
        row.addView(titleBlock, new LinearLayout.LayoutParams(
            0,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            1f
        ));
        return row;
    }

    private View buildAssistantCard() {
        LinearLayout card = card();
        assistantStatus = statusBadge("Checking default assistant…");
        card.addView(assistantStatus, matchWrap(0, dp(14)));

        Button defaults = primaryButton("Open default assistant settings");
        defaults.setOnClickListener(view -> openDefaultAssistantSettings());
        card.addView(defaults, matchWrap(0, dp(10)));

        Button battery = secondaryButton("Open battery optimisation settings");
        battery.setOnClickListener(view -> openBatterySettings());
        card.addView(battery, matchWrap());

        TextView note = note(
            "In Android Settings, open Digital assistant app and select Jarvis. "
                + "Set Jarvis battery use to Unrestricted for the best always-on result."
        );
        card.addView(note, matchWrap(dp(14), 0));
        return card;
    }

    private View buildWakeCard() {
        LinearLayout card = card();

        wakeEnabled = new Switch(this);
        dedicatedWake = new Switch(this);
        assistantWakeAlways = new Switch(this);

        card.addView(toggleRow(
            "Wake word",
            "Listen for Jarvis when voice mode is closed.",
            wakeEnabled
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Dedicated detector",
            "Sherpa-ONNX runs fully on the phone and listens only for the Jarvis keyword.",
            dedicatedWake
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Always on as default assistant",
            "Keep the detector armed while Jarvis is Android's selected assistant.",
            assistantWakeAlways
        ), matchWrap(0, dp(14)));

        wakeEngineStatus = statusBadge("Checking wake-word engine…");
        card.addView(wakeEngineStatus, matchWrap(0, dp(14)));

        wakePhrase = field("Wake phrase", false);
        card.addView(fieldGroup("Wake phrase", wakePhrase), matchWrap(0, dp(14)));

        wakeSensitivity = spinner(List.of(
            "Balanced",
            "More sensitive",
            "Fewer false wakes"
        ));
        card.addView(choiceGroup("Detection sensitivity", wakeSensitivity), matchWrap(0, dp(12)));

        TextView note = note(
            "The dedicated detector runs fully offline and needs no account "
                + "or credential. Android requires a silent foreground-service "
                + "disclosure while the microphone remains active."
        );
        card.addView(note, matchWrap(dp(14), dp(14)));

        Button notificationSettings = secondaryButton(
            "Wake-word notification settings"
        );
        notificationSettings.setOnClickListener(
            view -> openWakeNotificationSettings()
        );
        card.addView(notificationSettings, matchWrap());

        dedicatedWake.setOnCheckedChangeListener(
            (button, checked) -> updateWakeControls()
        );
        return card;
    }

    private View buildVoiceCard() {
        LinearLayout card = card();

        conversationMode = spinner(List.of("Standard — recommended", "Live — experimental"));
        card.addView(choiceGroup("Conversation mode", conversationMode), matchWrap(0, dp(14)));

        voice = spinner(VoiceCatalog.labels());
        card.addView(choiceGroup("Voice", voice), matchWrap(0, dp(14)));

        responsiveness = spinner(List.of("Fast", "Balanced", "Patient"));
        card.addView(choiceGroup("Turn detection", responsiveness), matchWrap(0, dp(14)));

        keepOpen = new Switch(this);
        standardAutoListen = new Switch(this);
        card.addView(toggleRow(
            "Continuous conversation",
            "Keep listening until you end voice mode.",
            keepOpen
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Standard mode follow-up",
            "Listen again automatically after Jarvis finishes speaking.",
            standardAutoListen
        ), matchWrap());
        return card;
    }


    private View buildVoiceFoundationCard() {
        LinearLayout card = card();

        voiceFoundationStatus = note(
            new VoiceDiagnosticsStore(this).summary()
        );
        voiceFoundationStatus.setTextIsSelectable(true);
        card.addView(
            voiceFoundationStatus,
            matchWrap(0, dp(12))
        );

        Button refresh = secondaryButton(
            "Refresh voice diagnostics"
        );
        refresh.setOnClickListener(view ->
            updateVoiceFoundationStatus()
        );
        card.addView(refresh, matchWrap(0, dp(10)));

        Button systemTest = primaryButton(
            "Run Jarvis system test"
        );
        systemTest.setOnClickListener(view ->
            runJarvisSystemTest()
        );
        card.addView(systemTest, matchWrap(0, dp(10)));

        Button resetDiagnostics = secondaryButton(
            "Reset diagnostics counters"
        );
        resetDiagnostics.setOnClickListener(view -> {
            new VoiceDiagnosticsStore(this).resetCounters();
            updateVoiceFoundationStatus();
            Toast.makeText(
                this,
                "Diagnostics counters reset",
                Toast.LENGTH_SHORT
            ).show();
        });
        card.addView(resetDiagnostics, matchWrap());

        return card;
    }

    private void updateVoiceFoundationStatus() {
        if (voiceFoundationStatus == null) return;
        voiceFoundationStatus.setText(
            new VoiceDiagnosticsStore(this).summary()
        );
    }

    private void runJarvisSystemTest() {
        if (voiceFoundationStatus == null) return;
        voiceFoundationStatus.setText(
            "Running Jarvis system test…"
        );
        String configured = coreUrl == null
            ? ""
            : coreUrl.getText().toString();
        String configuredRemote = remoteCoreUrl == null
            ? ""
            : remoteCoreUrl.getText().toString();
        new JarvisSystemTest(this).run(configured, configuredRemote, result -> {
            voiceFoundationStatus.setText(
                result.report + "\n\n"
                    + new VoiceDiagnosticsStore(this).summary()
            );
            Toast.makeText(
                this,
                result.passed
                    ? "Jarvis system test passed"
                    : "Jarvis system test needs attention",
                Toast.LENGTH_LONG
            ).show();
        });
    }

    private View buildBehaviourCard() {
        LinearLayout card = card();

        assistantOverlay = new Switch(this);
        assistantStartVoice = new Switch(this);
        startWithVoice = new Switch(this);
        backgroundConversations = new Switch(this);

        card.addView(toggleRow(
            "Compact assistant overlay",
            "Show Jarvis above the current app instead of opening full chat.",
            assistantOverlay
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Listen when overlay opens",
            "Start the microphone immediately after Side-button invocation.",
            assistantStartVoice
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Start voice when Jarvis opens",
            "Begin voice mode when the full app is opened.",
            startWithVoice
        ), matchWrap());
        card.addView(divider(), matchWrap());
        card.addView(toggleRow(
            "Background conversations",
            "Allow an active voice conversation to continue outside the app.",
            backgroundConversations
        ), matchWrap());
        return card;
    }

    private View buildCoreCard() {
        LinearLayout card = card();
        coreUrl = field("LAN URL or stable hostname", false);
        remoteCoreUrl = field("Remote HTTPS or Tailscale URL", false);
        mobileToken = field("Mobile voice token", true);
        userName = field("Aaron", false);
        card.addView(fieldGroup("Jarvis Core LAN URL", coreUrl), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Remote Core URL — optional", remoteCoreUrl), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Mobile voice token", mobileToken), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Your name", userName), matchWrap());
        return card;
    }

    private View buildHomeAssistantCard() {
        LinearLayout card = card();
        homeAssistantUrl = field("Home Assistant URL", false);
        homeAssistantToken = field("Home Assistant long-lived token", true);
        pipeline = field("Assist pipeline ID — optional", false);
        card.addView(fieldGroup("Home Assistant URL", homeAssistantUrl), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Long-lived token", homeAssistantToken), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Assist pipeline ID", pipeline), matchWrap());
        return card;
    }

    private View buildDeveloperCard() {
        LinearLayout card = card();
        developerUrl = field("https://developer.example", false);
        developerToken = field("Developer access token", true);
        remoteDeveloperUrl = field("Secure HTTPS or Tailscale URL", false);
        developerWorkspace = spinner(List.of("Jarvis Wear", "Jarvis"));
        card.addView(fieldGroup("Developer gateway URL", developerUrl), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Remote Developer URL", remoteDeveloperUrl), matchWrap(0, dp(14)));
        card.addView(fieldGroup("Developer access token", developerToken), matchWrap(0, dp(14)));
        card.addView(choiceGroup("Default workspace", developerWorkspace), matchWrap());
        card.addView(note("Developer access uses a separate encrypted credential. Codex credentials remain on Ubuntu."), matchWrap(dp(14), 0));
        return card;
    }

    private void loadSettings() {
        loadingForm = true;
        coreUrl.setText(store.coreUrl());
        remoteCoreUrl.setText(store.remoteCoreUrl());
        userName.setText(store.userName());
        conversationMode.setSelection(
            ConversationMode.STANDARD.equals(store.conversationMode()) ? 0 : 1
        );
        voice.setSelection(VoiceCatalog.indexOf(store.voiceId()));
        responsiveness.setSelection(switch (store.vadEagerness()) {
            case "medium" -> 1;
            case "low" -> 2;
            default -> 0;
        });
        wakeSensitivity.setSelection(sensitivityPosition(store.wakeSensitivity()));

        keepOpen.setChecked(store.keepConversationOpen());
        standardAutoListen.setChecked(store.standardAutoListen());
        wakeEnabled.setChecked(store.wakeEnabled());
        dedicatedWake.setChecked(store.dedicatedWakeEnabled());
        wakePhrase.setText(store.wakePhrase());
        backgroundConversations.setChecked(store.backgroundConversations());
        startWithVoice.setChecked(store.startWithVoice());
        assistantWakeAlways.setChecked(store.assistantWakeAlways());
        assistantOverlay.setChecked(store.assistantOverlayEnabled());
        assistantStartVoice.setChecked(store.assistantStartsVoice());

        homeAssistantUrl.setText(store.homeAssistantUrl());
        pipeline.setText(store.homeAssistantPipeline());
        developerUrl.setText(store.developerUrl());
        remoteDeveloperUrl.setText(store.remoteDeveloperUrl());
        developerWorkspace.setSelection("jarvis".equals(store.developerWorkspace()) ? 1 : 0);
        if (!store.developerToken().isBlank()) developerToken.setHint("Saved securely — leave blank to keep it");

        if (store.hasMobileToken()) {
            mobileToken.setHint("Saved securely — leave blank to keep it");
        }
        if (store.hasHomeAssistantToken()) {
            homeAssistantToken.setHint("Saved securely — leave blank to keep it");
        }


        updateAssistantStatus();
        updateVoiceFoundationStatus();
        updateWakeControls();
        savedForm = formState();
        loadingForm = false;
        updateSaveStatus();
    }

    private void saveSettings() {
        try {
            CoreUrl.validateBase(coreUrl.getText().toString());
            String remoteUrl = remoteCoreUrl.getText().toString().trim();
            if (!remoteUrl.isBlank()) CoreUrl.validateBase(remoteUrl);

            VoiceCatalog.Entry selectedVoice = VoiceCatalog.at(voice.getSelectedItemPosition());
            String selectedMode = conversationMode.getSelectedItemPosition() == 0
                ? ConversationMode.STANDARD
                : ConversationMode.LIVE;
            String eagerness = switch (responsiveness.getSelectedItemPosition()) {
                case 1 -> "medium";
                case 2 -> "low";
                default -> "high";
            };

            store.saveProduct(
                coreUrl.getText().toString(),
                mobileToken.getText().toString(),
                userName.getText().toString(),
                selectedMode,
                selectedVoice.id,
                eagerness,
                keepOpen.isChecked(),
                standardAutoListen.isChecked(),
                wakeEnabled.isChecked(),
                wakePhrase.getText().toString(),
                backgroundConversations.isChecked(),
                startWithVoice.isChecked(),
                homeAssistantUrl.getText().toString(),
                homeAssistantToken.getText().toString(),
                pipeline.getText().toString()
            );
            store.setRemoteCoreUrl(remoteUrl);
            String developerBase = developerUrl.getText().toString().trim();
            if (!developerBase.isBlank()) CoreUrl.validateBase(developerBase);
            store.setDeveloperUrl(developerBase);
            String remoteDeveloperBase = remoteDeveloperUrl.getText().toString().trim();
            if (!remoteDeveloperBase.isBlank()) CoreUrl.validateBase(remoteDeveloperBase);
            store.setRemoteDeveloperUrl(remoteDeveloperBase);
            if (!developerToken.getText().toString().isBlank()) store.setDeveloperToken(developerToken.getText().toString());
            store.setDeveloperWorkspace(developerWorkspace.getSelectedItemPosition() == 1 ? "jarvis" : "jarvis-wear");
            store.setAssistantOptions(
                assistantWakeAlways.isChecked(),
                assistantOverlay.isChecked(),
                assistantStartVoice.isChecked()
            );
            store.setWakeWordOptions(
                dedicatedWake.isChecked(),
                selectedSensitivity()
            );

            mobileToken.setText("");
            homeAssistantToken.setText("");
            developerToken.setText("");
            loadSettings();
            applySavedRuntimeSettings();

            Toast.makeText(
                this,
                "Settings saved",
                Toast.LENGTH_LONG
            ).show();
        } catch (Exception exception) {
            Toast.makeText(
                this,
                "Could not save settings: " + safeMessage(exception),
                Toast.LENGTH_LONG
            ).show();
        }
    }

    private void updateWakeControls() {
        if (dedicatedWake == null) return;

        boolean dedicated = dedicatedWake.isChecked();

        wakePhrase.setEnabled(!dedicated);
        wakePhrase.setAlpha(dedicated ? 0.55f : 1f);

        wakeSensitivity.setEnabled(dedicated);
        wakeSensitivity.setAlpha(dedicated ? 1f : 0.55f);

        if (dedicated) {
            wakePhrase.setText("jarvis");
            setStatusBadge(
                wakeEngineStatus,
                "Dedicated offline Jarvis detector ready",
                true
            );
        } else {
            setStatusBadge(
                wakeEngineStatus,
                "Android speech-recognition fallback selected",
                false
            );
        }
    }

    private void updateAssistantStatus() {
        boolean active = JarvisVoiceInteractionService.isActiveAssistant(this);
        setStatusBadge(
            assistantStatus,
            active
                ? "Jarvis is the default Android assistant"
                : "Jarvis is not the default Android assistant",
            active
        );
    }

    private void openWakeNotificationSettings() {
        try {
            startActivity(
                new Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                    .putExtra(
                        Settings.EXTRA_APP_PACKAGE,
                        getPackageName()
                    )
                    .putExtra(
                        Settings.EXTRA_CHANNEL_ID,
                        VoiceService.WAKE_NOTIFICATION_CHANNEL_ID
                    )
            );
        } catch (Exception exception) {
            startActivity(
                new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(
                        Settings.EXTRA_APP_PACKAGE,
                        getPackageName()
                    )
            );
        }
    }

    private void openDefaultAssistantSettings() {
        Intent defaults = new Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS);
        if (defaults.resolveActivity(getPackageManager()) != null) {
            startActivity(defaults);
            return;
        }

        try {
            RoleManager roles = getSystemService(RoleManager.class);
            if (roles != null && roles.isRoleAvailable(RoleManager.ROLE_ASSISTANT)) {
                startActivityForResult(
                    roles.createRequestRoleIntent(RoleManager.ROLE_ASSISTANT),
                    REQUEST_ASSISTANT_ROLE
                );
                return;
            }
        } catch (Exception ignored) {}

        try {
            startActivity(new Intent(Settings.ACTION_VOICE_INPUT_SETTINGS));
        } catch (Exception exception) {
            Toast.makeText(
                this,
                "Open Settings → Apps → Choose default apps → Digital assistant app",
                Toast.LENGTH_LONG
            ).show();
        }
    }

    private void openBatterySettings() {
        try {
            startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
        } catch (Exception exception) {
            Intent details = new Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:" + getPackageName())
            );
            startActivity(details);
        }
    }

    private void applySavedRuntimeSettings() {
        JarvisVoiceInteractionService.refreshWakeIfActive(this);

        boolean microphoneGranted =
            checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED;
        boolean assistantHostsWake =
            store.assistantWakeAlways()
                && JarvisVoiceInteractionService.isActiveAssistant(this);

        if (store.wakeEnabled() && !microphoneGranted) {
            requestPermissions(
                new String[] { android.Manifest.permission.RECORD_AUDIO },
                REQUEST_WAKE_PERMISSION
            );
            return;
        }

        String action =
            store.wakeEnabled() && !assistantHostsWake
                ? VoiceService.ACTION_ARM_WAKE
                : VoiceService.ACTION_APPLY_SETTINGS;
        startForegroundService(
            new Intent(this, VoiceService.class).setAction(action)
        );
    }

    @Override public void onRequestPermissionsResult(
        int requestCode,
        String[] permissions,
        int[] grantResults
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQUEST_WAKE_PERMISSION) return;
        if (grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            applySavedRuntimeSettings();
        } else {
            Toast.makeText(
                this,
                "Wake word needs microphone permission",
                Toast.LENGTH_LONG
            ).show();
        }
    }

    @Override protected void onResume() {
        super.onResume();
        if (assistantStatus != null) updateAssistantStatus();
    }

    @Override protected void onActivityResult(
        int requestCode,
        int resultCode,
        Intent data
    ) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_ASSISTANT_ROLE) {
            updateAssistantStatus();
            JarvisVoiceInteractionService.refreshWakeIfActive(this);
        }
    }

    private void clearChat() {
        startForegroundService(
            new Intent(this, VoiceService.class)
                .setAction(VoiceService.ACTION_NEW_CHAT)
        );
        Toast.makeText(
            this,
            "New chat started",
            Toast.LENGTH_SHORT
        ).show();
    }

    private View sectionHeader(String titleValue, String noteValue) {
        LinearLayout block = new LinearLayout(this);
        block.setOrientation(LinearLayout.VERTICAL);
        TextView title = text(titleValue, 17, BLACK);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        block.addView(title, matchWrap());
        TextView note = text(noteValue, 13, MID);
        note.setLineSpacing(0f, 1.12f);
        note.setPadding(0, dp(4), 0, 0);
        block.addView(note, matchWrap());
        return block;
    }

    private View expandableSection(String titleValue, String noteValue, View content, boolean expanded) {
        LinearLayout shell = card(); shell.setPadding(dp(16), dp(4), dp(16), dp(12));
        LinearLayout header = new LinearLayout(this); header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL); header.setPadding(0, dp(10), 0, dp(8));
        LinearLayout copy = new LinearLayout(this); copy.setOrientation(LinearLayout.VERTICAL);
        TextView title = text(titleValue, 17, BLACK); title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        TextView note = text(noteValue, 12, MID); note.setPadding(0, dp(3), dp(12), 0);
        copy.addView(title, matchWrap()); copy.addView(note, matchWrap());
        header.addView(copy, new LinearLayout.LayoutParams(0, -2, 1f));
        TextView indicator = text(expanded ? "−" : "+", 22, MID); indicator.setGravity(Gravity.CENTER);
        header.addView(indicator, new LinearLayout.LayoutParams(dp(36), dp(44)));
        content.setVisibility(expanded ? View.VISIBLE : View.GONE); shell.addView(header, matchWrap()); shell.addView(content, matchWrap());
        header.setMinimumHeight(dp(48));
        header.setContentDescription(titleValue);
        header.setStateDescription(expanded ? "Expanded" : "Collapsed");
        header.setOnClickListener(view -> {
            boolean opening = content.getVisibility() != View.VISIBLE;
            indicator.setText(opening ? "−" : "+");
            header.setStateDescription(opening ? "Expanded" : "Collapsed");
            if (opening) {
                content.setVisibility(View.VISIBLE); content.setAlpha(0f); content.setTranslationY(-dp(8));
                content.animate().alpha(1f).translationY(0f).setDuration(180L).start();
            } else {
                content.animate().alpha(0f).translationY(-dp(6)).setDuration(140L)
                    .withEndAction(() -> { content.setVisibility(View.GONE); content.setAlpha(1f); content.setTranslationY(0f); }).start();
            }
        });
        return shell;
    }

    private LinearLayout card() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(16), dp(16), dp(16));
        card.setBackground(rounded(SOFT, 20, 1, LINE));
        return card;
    }

    private View toggleRow(String titleValue, String noteValue, Switch control) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(10), 0, dp(10));

        LinearLayout copy = new LinearLayout(this);
        copy.setOrientation(LinearLayout.VERTICAL);
        TextView title = text(titleValue, 15, BLACK);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        copy.addView(title, matchWrap());
        TextView note = text(noteValue, 12, MID);
        note.setLineSpacing(0f, 1.08f);
        note.setPadding(0, dp(3), dp(12), 0);
        copy.addView(note, matchWrap());
        row.addView(copy, new LinearLayout.LayoutParams(
            0,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            1f
        ));

        control.setContentDescription(titleValue);
        control.setMinHeight(dp(48));
        control.setText("");
        control.setShowText(false);
        control.setMinWidth(dp(48));
        row.addView(control, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        return row;
    }

    private View fieldGroup(String labelValue, EditText value) {
        LinearLayout group = new LinearLayout(this);
        group.setOrientation(LinearLayout.VERTICAL);
        TextView label = text(labelValue, 13, MID);
        label.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        group.addView(label, matchWrap(0, dp(7)));
        value.setContentDescription(labelValue);
        group.addView(value, matchWrap());
        return group;
    }

    private View choiceGroup(String labelValue, Spinner value) {
        LinearLayout group = new LinearLayout(this);
        group.setOrientation(LinearLayout.VERTICAL);
        TextView label = text(labelValue, 13, MID);
        label.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        group.addView(label, matchWrap(0, dp(7)));
        value.setContentDescription(labelValue);
        group.addView(value, matchWrap());
        return group;
    }

    private Spinner spinner(List<String> values) {
        Spinner spinner = new BubbleSpinner(values);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(
            this,
            android.R.layout.simple_spinner_item,
            values
        ) {
            @Override public View getView(int position, View convertView, ViewGroup parent) {
                TextView row = (TextView) super.getView(position, convertView, parent);
                row.setText(getItem(position) + "   ▾"); row.setTextSize(15); row.setTextColor(BLACK);
                row.setSingleLine(false);
                row.setEllipsize(null);
                row.setGravity(Gravity.CENTER_VERTICAL); row.setPadding(dp(14), dp(10), dp(12), dp(10));
                return row;
            }
        };
        spinner.setAdapter(adapter);
        spinner.setMinimumHeight(dp(50));
        spinner.setBackground(rounded(WHITE, 18, 1, LINE));
        return spinner;
    }

    /** A rounded selector backed by a soft bottom bubble instead of the platform dropdown. */
    private final class BubbleSpinner extends Spinner {
        private final List<String> choices;
        BubbleSpinner(List<String> choices) { super(SettingsActivity.this); this.choices = List.copyOf(choices); }
        @Override public boolean performClick() {
            Dialog dialog = new Dialog(SettingsActivity.this);
            LinearLayout panel = new LinearLayout(SettingsActivity.this);
            panel.setOrientation(LinearLayout.VERTICAL); panel.setPadding(dp(14), dp(14), dp(14), dp(14));
            panel.setBackground(rounded(WHITE, 26, 1, LINE));
            TextView heading = text("Choose an option", 16, BLACK);
            heading.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
            panel.addView(heading, matchWrap(0, dp(8)));
            ScrollView list = new ScrollView(SettingsActivity.this);
            LinearLayout rows = new LinearLayout(SettingsActivity.this); rows.setOrientation(LinearLayout.VERTICAL);
            for (int index = 0; index < choices.size(); index++) {
                int selection = index;
                TextView row = text(choices.get(index), 15, BLACK);
                row.setGravity(Gravity.CENTER_VERTICAL); row.setPadding(dp(14), 0, dp(14), 0);
                row.setMinHeight(dp(48));
                row.setBackground(rounded(index == getSelectedItemPosition() ? SOFT : WHITE, 16, 0, Color.TRANSPARENT));
                row.setOnClickListener(view -> { setSelection(selection); dialog.dismiss(); });
                rows.addView(row, matchWrap(0, dp(3)));
            }
            list.addView(rows, new ScrollView.LayoutParams(-1, -2));
            panel.addView(list, new LinearLayout.LayoutParams(-1, 0, 1f));
            dialog.setContentView(panel); dialog.show();
            Window window = dialog.getWindow();
            if (window != null) {
                window.setBackgroundDrawableResource(android.R.color.transparent);
                window.setGravity(Gravity.BOTTOM); window.setDimAmount(0.18f);
                window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
                WindowManager.LayoutParams params = window.getAttributes();
                params.width = WindowManager.LayoutParams.MATCH_PARENT;
                params.height = Math.min(dp(520), getResources().getDisplayMetrics().heightPixels * 3 / 4);
                params.horizontalMargin = 0.025f; params.verticalMargin = 0.018f;
                window.setAttributes(params);
                panel.setTranslationY(dp(24)); panel.setAlpha(0f);
                panel.animate().translationY(0f).alpha(1f).setDuration(180L).start();
            }
            return true;
        }
    }

    private EditText field(String hint, boolean password) {
        EditText value = new EditText(this);
        value.setHint(hint);
        value.setHintTextColor(Color.rgb(135, 135, 135));
        value.setTextColor(BLACK);
        value.setTextSize(15);
        value.setSingleLine(true);
        value.setMinHeight(dp(50));
        value.setPadding(dp(13), dp(10), dp(13), dp(10));
        value.setBackground(rounded(WHITE, 14, 1, LINE));
        if (password) {
            value.setInputType(
                InputType.TYPE_CLASS_TEXT
                    | InputType.TYPE_TEXT_VARIATION_PASSWORD
            );
        } else {
            value.setInputType(
                InputType.TYPE_CLASS_TEXT
                    | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            );
        }
        return value;
    }

    private TextView statusBadge(String value) {
        TextView badge = text(value, 13, MID);
        badge.setGravity(Gravity.CENTER_VERTICAL);
        badge.setPadding(dp(12), dp(9), dp(12), dp(9));
        badge.setBackground(rounded(WHITE, 14, 1, LINE));
        return badge;
    }

    private void setStatusBadge(TextView badge, String value, boolean active) {
        if (badge == null) return;
        badge.setText(value);
        badge.setTextColor(active ? WHITE : MID);
        badge.setBackground(rounded(active ? BLACK : WHITE, 14, 1, active ? BLACK : LINE));
    }

    private TextView note(String value) {
        TextView note = text(value, 12, MID);
        note.setLineSpacing(0f, 1.12f);
        return note;
    }

    private Button primaryButton(String label) {
        Button value = new Button(this);
        value.setText(label);
        value.setAllCaps(false);
        value.setTextSize(15);
        value.setTextColor(WHITE);
        value.setMinHeight(dp(52));
        JarvisUi.styleButton(value, "Save changes".equals(label));
        return value;
    }

    private Button secondaryButton(String label) {
        Button value = new Button(this);
        value.setText(label);
        value.setAllCaps(false);
        value.setTextSize(15);
        value.setTextColor(BLACK);
        value.setMinHeight(dp(52));
        JarvisUi.styleButton(value, false);
        return value;
    }

    private ImageButton iconButton(int icon, String description) {
        ImageButton value = new ImageButton(this);
        value.setImageResource(icon);
        value.setColorFilter(BLACK);
        value.setContentDescription(description);
        value.setPadding(dp(10), dp(10), dp(10), dp(10));
        value.setBackground(rounded(SOFT, 21, 0, Color.TRANSPARENT));
        return value;
    }

    private View divider() {
        View divider = new View(this);
        divider.setBackgroundColor(LINE);
        divider.setMinimumHeight(dp(1));
        return divider;
    }

    private TextView text(String value, int size, int colour) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(colour);
        view.setTypeface(Typeface.create("sans-serif", Typeface.NORMAL));
        return view;
    }

    private GradientDrawable rounded(
        int fill,
        int radiusDp,
        int strokeDp,
        int strokeColour
    ) {
        GradientDrawable background = new GradientDrawable();
        background.setColor(fill);
        background.setCornerRadius(dp(radiusDp));
        if (strokeDp > 0) background.setStroke(dp(strokeDp), strokeColour);
        return background;
    }

    private float selectedSensitivity() {
        return switch (wakeSensitivity.getSelectedItemPosition()) {
            case 1 -> 0.78f;
            case 2 -> 0.50f;
            default -> 0.65f;
        };
    }

    private int sensitivityPosition(float value) {
        if (value >= 0.72f) return 1;
        if (value <= 0.56f) return 2;
        return 0;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return matchWrap(0, 0);
    }

    private LinearLayout.LayoutParams matchWrap(int top, int bottom) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        );
        params.topMargin = top;
        params.bottomMargin = bottom;
        return params;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static String safeMessage(Exception exception) {
        String value = exception.getMessage();
        return value == null || value.isBlank()
            ? exception.getClass().getSimpleName()
            : value;
    }
}
