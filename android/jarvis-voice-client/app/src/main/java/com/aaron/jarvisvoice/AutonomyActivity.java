package com.aaron.jarvisvoice;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.ViewTreeObserver;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import org.json.JSONArray;
import org.json.JSONObject;

/** Plain-language, evidence-backed development dashboard. Never an authority toggle. */
public final class AutonomyActivity extends Activity {
    private LinearLayout content;
    private final java.util.Set<String> expanded = new java.util.HashSet<>();
    private boolean primaryShown;
    private AutonomyClient client;
    private AutonomyClient stopClient;
    private boolean stopping;
    private JSONObject state;
    private boolean busy;
    private boolean observing;
    private boolean productLoading;
    private boolean focusPreview;
    private int renderRevision;
    private ScrollView scroll;
    private View previewAnchor;
    private ImprovementApiClient improvements;
    private DevelopmentRequestStore requests;
    private JSONObject developmentRequest;
    private String requestError;
    private boolean requestLoading;
    private String selectedRequestId = "";
    private JSONObject productPreview;
    private String productKind = "";
    private String productIdentity = "";
    private String productError;
    private JSONObject pendingBoundedApproval;
    private static final int CONFIRM_BOUNDED_OWNER = 701;
    private JSONObject discoveryPage;
    private int discoveryOffset;
    private boolean discoveryLoading;
    private String discoveryError;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable refreshLoop = new Runnable() {
        @Override public void run() {
            if (isFinishing() || isDestroyed()) return;
            // Do not rebuild a review while the owner is reading or confirming it.
            if (!productLoading && productPreview == null && productError == null) refresh();
            handler.postDelayed(this, 5000);
        }
    };

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        client = new AutonomyClient(new SecureStore(this));
        stopClient = new AutonomyClient(new SecureStore(this));
        improvements = new ImprovementApiClient(this);
        requests = new DevelopmentRequestStore(this);
        scroll = new ScrollView(this);
        scroll.setBackgroundColor(JarvisUi.WHITE);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        int padding = JarvisUi.dp(this, JarvisUi.PAGE_MARGIN);
        content.setPadding(padding, padding, padding, padding);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                | android.view.WindowInsets.Type.ime());
            content.setPadding(padding + bars.left, padding + bars.top, padding + bars.right, padding + bars.bottom);
            return insets;
        });
        scroll.addView(content);
        setContentView(scroll);
    }
    @Override protected void onResume() {
        super.onResume(); handler.removeCallbacks(refreshLoop); refresh(); handler.postDelayed(refreshLoop, 5000);
    }
    @Override protected void onPause() { handler.removeCallbacks(refreshLoop); super.onPause(); }
    @Override protected void onDestroy() { handler.removeCallbacksAndMessages(null); client.close(); stopClient.close(); super.onDestroy(); }

    private void refresh() {
        if (busy || observing || isFinishing() || isDestroyed()) return;
        refreshRequest();
        observing = true;
        client.observe((value, error) -> {
            observing = false;
            if (isFinishing() || isDestroyed()) return;
            state = error == null ? value : null;
            // A review click may be queued behind this read. Do not replace its loading UI.
            if (!busy) render(error);
        });
    }

    private void render(String error) {
        if (isFinishing() || isDestroyed()) return;
        int position = scroll.getScrollY();
        int revision = ++renderRevision;
        previewAnchor = null;
        renderContent(error);
        View destination = focusPreview ? previewAnchor : null;
        focusPreview = false;
        scroll.getViewTreeObserver().addOnGlobalLayoutListener(new ViewTreeObserver.OnGlobalLayoutListener() {
            @Override public void onGlobalLayout() {
                if (scroll.getViewTreeObserver().isAlive())
                    scroll.getViewTreeObserver().removeOnGlobalLayoutListener(this);
                if (revision != renderRevision || isFinishing() || isDestroyed()) return;
                scroll.scrollTo(0, destination == null ? position : destination.getTop());
            }
        });
    }

    private void renderContent(String error) {
        content.removeAllViews();
        primaryShown = false;
        Button back = button("Back", this::finish);
        back.setLayoutParams(new LinearLayout.LayoutParams(-2, -2));
        TextView title = heading("Improve Jarvis");
        title.setTextSize(28);
        text("See what Jarvis is reviewing, choose improvements and follow their progress.");
        if (state != null && boundedImplementation() != null) {
            renderBoundedImprovements(error);
            return;
        }
        if (state != null) renderDiscovery();
        renderRequest();
        if ("prepare".equals(productKind)) renderProductPreview();
        if (state == null) {
            heading("Needs attention");
            text(error == null ? "Checking the latest status…" : "Status is unavailable. Check again before continuing.");
            if (error != null) disclosure("Connection details", () -> text(error));
            if (!"prepare".equals(productKind)) renderProductPreview();
        } else {
            heading("In progress");
            JSONObject lifecycle = state.optJSONObject("development_status");
            heading(ImprovementLabels.status(lifecycle));
            if (lifecycle != null && !lifecycle.isNull("task_id")) {
                String taskId = lifecycle.optString("task_id");
                if (lifecycle.optBoolean("approval_accepted") && "approval_requested".equals(lifecycle.optString("status")))
                    button("Review start", () -> loadProduct("activation", taskId));
                if (lifecycle.optBoolean("proposal_available") && "review_required".equals(lifecycle.optString("status")))
                    button("Review changes", () -> loadProduct("proposal", taskId));
            }
            if (!"prepare".equals(productKind)) renderProductPreview();
            JSONObject task = state.optJSONObject("development_task");
            // An old task envelope must not offer another approval during execution or review.
            String phase = lifecycle == null ? "" : lifecycle.optString("status");
            if (task != null && !java.util.Set.of("running", "review_pending", "review_required", "failed").contains(phase))
                renderDevelopmentTask(task, lifecycle != null && lifecycle.optBoolean("approval_accepted"));
            if ("STOPPED".equals(AutonomyPresentation.status(state)))
                text("Development is stopped. Normal Jarvis functions remain available.");
            button("Stop development", () -> confirm("stop"));
        }
        button("Check status", this::refresh);
        heading("Results");
        if (state != null) {
            JSONObject lifecycle = state.optJSONObject("development_status");
            if (lifecycle != null && "review_required".equals(lifecycle.optString("status")))
                text("Changes are ready for protected release review. They are not installed yet.");
            renderList(state.optJSONArray("recent_improvements"), "No released improvements with confirmed benefits yet.");
        } else text("Results are unavailable until the connection is restored.");
        disclosure("Previous requests and recovery", () -> {
            text("Open an existing request using its saved recovery ID. This only checks its recorded status.");
            button("Open existing development request", this::openExistingRequest);
            if (developmentRequest != null) {
                exactDetails("Request recovery details", developmentRequest);
                try {
                    if (!requestLoading && requestError == null && requests.pending() == null)
                        button("Request another improvement", this::requestImprovement);
                } catch (Exception invalid) { text("Check the saved request before making another."); }
            }
        });
        disclosure("Advanced details", () -> {
            button("Set up operator controls", this::enrollment);
            if (state != null) renderObservations();
        });
    }

    private JSONObject boundedImplementation() {
        JSONObject source = discoveryPage != null ? discoveryPage : state;
        JSONObject value = source == null ? null : source.optJSONObject("implementation");
        return value != null && "bounded-improvement-v1".equals(value.optString("protocol")) ? value : null;
    }

    private void renderBoundedImprovements(String error) {
        JSONObject implementation = boundedImplementation();
        button(stopping ? "Stopping development…" : "Stop development", this::stopBoundedWork);
        JSONObject page = discoveryPage == null ? state.optJSONObject("discovery") : discoveryPage;
        heading("Researching");
        text(ImprovementDashboard.coverage(page));
        disclosure("Research details", () -> {
            JSONArray findings = page == null ? null : page.optJSONArray("items");
            if (findings == null || findings.length() == 0) text("No new findings on this page.");
            else for (int i = 0; i < findings.length(); i++) {
                JSONObject finding = findings.optJSONObject(i);
                if (finding != null) { heading(ImprovementDashboard.title(finding)); text(ImprovementDashboard.findingStatus(finding)); }
            }
        });
        heading("Available improvements");
        JSONArray offers = implementation.optJSONArray("offers");
        ImprovementApprovalStore approvals = new ImprovementApprovalStore(this);
        int available = 0;
        if (offers != null) for (int i = 0; i < offers.length(); i++) {
            JSONObject offer = offers.optJSONObject(i);
            if (offer == null || !"available".equals(offer.optString("state"))) continue;
            available++;
            JSONObject detail = offer.optJSONObject("detail");
            if (detail == null) continue;
            heading(ImprovementDashboard.bounded(detail.optString("title"), "Improvement"));
            text(ImprovementDashboard.bounded(detail.optString("benefit"), "Review the expected benefit."));
            try {
                BoundedImprovementRequest.fields(offer, System.currentTimeMillis() / 1000);
                JSONObject request = offer.getJSONObject("request");
                int fileCount = request.getJSONArray("allowed_paths").length();
                text("Changes are limited to " + fileCount + (fileCount == 1 ? " reviewed file." : " reviewed files."));
                JSONArray criteria = detail.getJSONArray("acceptance");
                for (int j = 0; j < criteria.length(); j++) text("• " + criteria.getString(j));
                text(String.format(java.util.Locale.ROOT,
                    "Up to %s. Includes preparation, coding, tests and independent checks. Release stays a separate decision.",
                    BoundedImprovementRequest.costLabel(request.getLong("max_cost_microusd"))));
                if (request.optInt("verification_seconds") > 0)
                    text("App and Watch checks may take up to " + (request.getInt("verification_seconds") + 59) / 60 + " minutes. The AI time and spending limit stay the same.");
                if (approvals.pending(offer)) text("Approval sent or awaiting confirmation. Check status; no new approval is needed.");
                else button("Approve", () -> authenticateBoundedOwner(offer));
                disclosure("scope:" + offer.optString("id"), "Technical details", () -> { text(detail.optString("goal")); exactDetails("Bounded scope", request); });
            } catch (Exception invalid) { text("This improvement needs a fresh readiness check before approval."); }
        }
        if (available == 0) text("Jarvis is checking which improvements are ready for you to approve.");
        heading("In progress");
        renderBoundedWork(implementation, false);
        text("Stopping revokes queued approvals and stops development. Normal Jarvis functions remain available.");
        heading("Results");
        renderBoundedWork(implementation, true);
        renderProductPreview();
        renderList(state.optJSONArray("recent_improvements"), "No newly released benefits confirmed yet.");
        if (error != null) text(error);
        button("Check status", this::refresh);
        if (discoveryOffset > 0) button("Previous improvements", () -> loadDiscovery(Math.max(0, discoveryOffset - 5)));
        if (offers != null && offers.length() == 5) button("More improvements", () -> loadDiscovery(discoveryOffset + 5));
        disclosure("Advanced details", () -> {
            button("Set up operator controls", this::enrollment);
            renderObservations();
        });
    }

    private void stopBoundedWork() {
        if (stopping) return;
        stopping = true;
        pendingBoundedApproval = null;
        render(null);
        // Separate work queue: an in-flight read or approval cannot queue ahead of Stop.
        stopClient.status((current, readError) -> {
            if (isFinishing() || isDestroyed()) return;
            if (readError != null || current == null) {
                stopping = false;
                render("Stop could not be confirmed. Check the connection and try Stop again.");
                return;
            }
            stopClient.control("stop", current.optString("guardian_generation"), (result, stopError) -> {
                stopping = false;
                if (isFinishing() || isDestroyed()) return;
                if (stopError != null) render("Stop could not be confirmed. " + stopError);
                else { discoveryPage = null; discoveryOffset = 0; refresh(); }
            });
        });
    }

    private void authenticateBoundedOwner(JSONObject offer) {
        if (pendingBoundedApproval != null || busy || stopping) return;
        android.app.KeyguardManager keyguard = getSystemService(android.app.KeyguardManager.class);
        if (keyguard == null || !keyguard.isDeviceSecure()) {
            render("A secure phone lock is required to confirm an owner approval.");
            return;
        }
        android.content.Intent confirmation = keyguard.createConfirmDeviceCredentialIntent(
            "Approve improvement", "Confirm it is you. This authorizes only the displayed task and cost limit.");
        if (confirmation == null) { render("Owner verification is unavailable. Nothing was approved."); return; }
        try {
            // Freeze the exact displayed scope across the system authentication screen.
            pendingBoundedApproval = new JSONObject(offer.toString());
            startActivityForResult(confirmation, CONFIRM_BOUNDED_OWNER);
        } catch (Exception unavailable) {
            pendingBoundedApproval = null;
            render("Owner verification could not start. Nothing was approved.");
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, android.content.Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != CONFIRM_BOUNDED_OWNER) return;
        JSONObject offer = pendingBoundedApproval;
        pendingBoundedApproval = null;
        if (resultCode != RESULT_OK || offer == null) {
            render("Approval cancelled. Nothing was sent.");
            return;
        }
        busy = true;
        render(null);
        client.approveImprovement(offer, new ImprovementApprovalStore(this), (result, failure) -> {
            busy = false;
            if (failure != null) render(failure);
            else { discoveryPage = null; discoveryOffset = 0; refresh(); }
        });
    }

    private void renderBoundedWork(JSONObject implementation, boolean results) {
        JSONArray work = implementation.optJSONArray("work");
        int count = 0;
        if (work != null) for (int i = 0; i < work.length(); i++) {
            JSONObject item = work.optJSONObject(i);
            if (item == null) continue;
            String phase = item.optString("state");
            boolean completed = java.util.Set.of("ready_for_release", "failed", "blocked", "reconciliation_required", "revoked", "expired").contains(phase);
            if (completed != results) continue;
            count++;
            heading(ImprovementDashboard.bounded(item.optString("title"), "Improvement"));
            text(switch (phase) {
                case "queued" -> "Approved · waiting for a safe start";
                case "preparing" -> "Preparing your improvement";
                case "running", "verifying" -> "Implementing and checking your improvement";
                case "ready_for_release" -> "Verified changes ready for release review. Not installed yet.";
                case "failed" -> "Checks found a problem. Other improvements can continue.";
                case "blocked" -> "Waiting for a required tool or source check. Other improvements can continue.";
                case "reconciliation_required" -> "Interrupted safely. The previous attempt will not be repeated automatically.";
                case "revoked" -> "Approval withdrawn by Stop or a protection change.";
                case "expired" -> "Approval expired before completion.";
                default -> "Checking progress";
            });
            if ("ready_for_release".equals(phase))
                button("Review changes", () -> loadProduct("proposal", item.optString("task_id")));
            disclosure("work:" + item.optString("grant_id"), "Task details", () -> exactDetails("Recorded progress", item));
        }
        if (count == 0) text(results ? "Completed checks will appear here." : "No approved work on this page.");
    }

    private void renderDiscovery() {
        JSONObject page = discoveryPage == null ? state.optJSONObject("discovery") : discoveryPage;
        heading("Researching");
        text(ImprovementDashboard.coverage(page));
        if (page != null) {
            JSONArray areas = page.optJSONArray("coverage");
            disclosure("Review coverage", () -> {
                if (areas != null) for (int i = 0; i < areas.length(); i++) {
                    JSONObject area = areas.optJSONObject(i);
                    if (area != null) text(ImprovementDashboard.bounded(area.optString("label"), "Area")
                        + " · " + ImprovementDashboard.areaStatus(area));
                }
                text("Source review uses bounded local checks. A finding is a suggestion, not proof of a defect or a released improvement.");
            });
        }
        heading("Available improvements");
        if (discoveryError != null) text("Suggestions could not be refreshed. Showing the last received page.");
        if (discoveryLoading) text("Loading suggestions…");
        JSONArray items = page == null ? null : page.optJSONArray("items");
        if (items == null || items.length() == 0) {
            text(page == null ? "Continuous review is not available from the connected service yet."
                : "No evidence-backed suggestions on this page yet. Reviews can continue independently of active work.");
            if (discoveryOffset > 0)
                button("Previous suggestions", () -> loadDiscovery(Math.max(0, discoveryOffset - ImprovementDashboard.PAGE_SIZE)));
            button("Refresh suggestions", () -> loadDiscovery(discoveryOffset));
            return;
        }
        int shown = Math.min(ImprovementDashboard.PAGE_SIZE, items.length());
        for (int i = 0; i < shown; i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null) continue;
            heading(ImprovementDashboard.title(item));
            text(ImprovementDashboard.benefit(item));
            text(ImprovementDashboard.findingStatus(item));
            // Discovery data is unprivileged. Even approval_available=true cannot
            // create an approval, Keystore operation, or execution request here.
            disclosure("finding:" + item.optString("id"), "Details: " + ImprovementDashboard.title(item),
                () -> exactDetails("Evidence and source", item));
        }
        int total = Math.max(shown, page.optInt("total", shown));
        text((discoveryOffset + 1) + "–" + (discoveryOffset + shown) + " of " + total + " suggestions");
        if (discoveryOffset > 0)
            button("Previous suggestions", () -> loadDiscovery(Math.max(0, discoveryOffset - ImprovementDashboard.PAGE_SIZE)));
        if (discoveryOffset + shown < total && discoveryOffset + shown <= 100000)
            button("More suggestions", () -> loadDiscovery(discoveryOffset + shown));
        button("Refresh suggestions", () -> loadDiscovery(discoveryOffset));
    }

    private void loadDiscovery(int offset) {
        if (discoveryLoading || busy || isFinishing() || isDestroyed()) return;
        discoveryLoading = true; discoveryError = null; render(null);
        client.improvements(offset, (value, error) -> {
            discoveryLoading = false;
            if (isFinishing() || isDestroyed()) return;
            discoveryError = error;
            if (error == null && value != null) { discoveryPage = value; discoveryOffset = offset; }
            if (!busy) render(null);
        });
    }

    private void renderObservations() {
        heading("Development observations");
        text(state.optString("explanation"));
        text(state.optString("observation_notice"));
        heading("Current activity");
        text(AutonomyPresentation.currentTitle(state));
        JSONObject current = state.optJSONObject("current");
        if (current != null) {
            text(current.optString("why")); text(current.optString("doing"));
            text(AutonomyPresentation.progress(state));
        }
        heading("Plans");
        JSONArray plans = state.optJSONArray("plans");
        if (plans == null || plans.length() == 0) text("No evidence-backed plans yet.");
        else for (int i = 0; i < plans.length(); i++) {
            JSONObject plan = plans.optJSONObject(i);
            if (plan != null) text("Considering · " + plan.optString("title"));
        }
        heading("Past improvements");
        renderList(state.optJSONArray("recent_improvements"), "No autonomous improvements installed yet.");
        heading("Experiments and rollbacks");
        renderList(state.optJSONArray("rollbacks"), "No rollback outcomes recorded.");
        heading("Capabilities");
        JSONArray capabilities = state.optJSONArray("capabilities");
        if (capabilities != null) for (int i = 0; i < capabilities.length(); i++) {
            JSONObject item = capabilities.optJSONObject(i);
            if (item != null) text(item.optString("category") + " · " + item.optString("name")
                + " · " + AutonomyPresentation.capability(item));
        }
        text("Not yet verified means there is no current evidence. It does not mean the capability is broken.");
        heading("Today"); text(state.optString("daily_summary", "No confirmed development activity."));
        exactDetails("Exact observation record", state);
    }

    private void renderRequest() {
        heading("Your latest request");
        if (requestError != null) {
            text("Your request needs attention. Check its recorded status before submitting anything else.");
            disclosure("Request connection details", () -> text(requestError));
        }
        if (developmentRequest != null) {
            text(developmentRequest.optString("goal"));
            text(ImprovementLabels.requestStatus(developmentRequest.optString("status")));

            if (!requestLoading && !("prepare".equals(productKind) && productPreview != null)
                    && "ready".equals(developmentRequest.optString("status")))
                button("Review plan", () -> loadProduct("prepare", Integer.toString(developmentRequest.optInt("candidate_id"))));
            if ("needs_review".equals(developmentRequest.optString("status"))) {
                text("No task has started.");
                button("Ask Jarvis to check the source", () -> startActivity(
                    new android.content.Intent(this, MainActivity.class)
                        .putExtra(MainActivity.EXTRA_DEVELOPMENT_SCOPE_REQUEST, developmentRequest.optString("request_id"))));
            }
            disclosure("Request details", () -> exactDetails("Exact request", developmentRequest));
        }
        try {
            if (requests.pending() != null) {
                text("The request has not been confirmed. Check status to recover the saved request; do not submit it again.");
            } else if (!requestLoading && requestError == null && developmentRequest == null) {
                button("Request an improvement", this::requestImprovement);
            }
        } catch (Exception invalid) { text("Saved request needs attention. Nothing will be resubmitted automatically."); }
    }

    private void openExistingRequest() {
        if (busy || requestLoading) {
            Toast.makeText(this, "A request is in progress. Try again after it finishes.", Toast.LENGTH_SHORT).show();
            return;
        }
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setHint("Existing development request UUID");
        new AlertDialog.Builder(this).setTitle("Open existing development request")
            .setMessage("Retrieve the exact saved request. This is read-only and does not create, prepare or approve a task.")
            .setView(input).setNegativeButton("Cancel", null)
            .setPositiveButton("Open", (dialog, which) -> selectExistingRequest(input.getText().toString().trim())).show();
    }

    private void selectExistingRequest(String id) {
        if (busy || requestLoading) {
            Toast.makeText(this, "A request is in progress. Try again after it finishes.", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            DevelopmentRequestStore.requireId(id);
            JSONObject pending = requests.pending();
            if (pending != null && !id.equals(pending.getString("request_id"))) {
                Toast.makeText(this, "Reconcile the pending request before opening another.", Toast.LENGTH_LONG).show();
                return;
            }
        } catch (Exception invalid) {
            Toast.makeText(this, "Enter a valid existing request UUID.", Toast.LENGTH_LONG).show();
            return;
        }
        // Pin the selected identity for this screen; do not acknowledge it until Core confirms it.
        selectedRequestId = id;
        developmentRequest = null;
        clearPreparationReview();
        requestError = "Loading existing request. Nothing is being submitted.";
        refreshRequest();
        render(null);
    }

    private void clearPreparationReview() {
        if (!"prepare".equals(productKind)) return;
        productKind = "";
        productIdentity = "";
        productPreview = null;
        productError = null;
        focusPreview = false;
    }

    private void requestImprovement() {
        EditText input = new EditText(this);
        input.setMinLines(3);
        input.setMaxLines(8);
        input.setHint("Describe the application improvement and the behavior you observed.");
        String objective = getIntent().getStringExtra("development_objective");
        if (objective != null) input.setText(objective);
        new AlertDialog.Builder(this).setTitle("Request an improvement")
            .setMessage("Jarvis records your objective for evidence and scope review. This does not start a task or authorize spending.")
            .setView(input).setNegativeButton("Cancel", null)
            .setPositiveButton("Record request", (dialog, which) -> submitRequest(input.getText().toString())).show();
    }

    private void submitRequest(String objective) {
        if (busy || requestLoading) return;
        try {
            JSONObject request = objective == null ? requests.pending() : requests.begin(objective);
            if (request == null) return;
            selectedRequestId = request.getString("request_id");
            developmentRequest = null;
            clearPreparationReview();
            requestLoading = true;
            improvements.requestDevelopment(request, requestCallback(selectedRequestId));
            render(null);
        } catch (Exception invalid) {
            requestError = "Request could not be prepared. Reconcile any existing request and check its description.";
            render(null);
        }
    }

    private void refreshRequest() {
        String id = selectedRequestId.isBlank() ? requests.lastRequestId() : selectedRequestId;
        if (requestLoading || id.isBlank()) return;
        if (developmentRequest != null && !id.equals(developmentRequest.optString("request_id"))) {
            developmentRequest = null;
            clearPreparationReview();
        }
        requestLoading = true;
        improvements.loadDevelopment(id, requestCallback(id));
    }

    private ImprovementApiClient.JsonCallback requestCallback(String expectedId) {
        return new ImprovementApiClient.JsonCallback() {
            @Override public void onSuccess(JSONObject result) {
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    requestLoading = false;
                    try {
                        requests.acknowledgeLookup(expectedId, result);
                        developmentRequest = result;
                        requestError = null;
                    } catch (Exception invalid) {
                        developmentRequest = null;
                        clearPreparationReview();
                        requestError = "Request identity could not be verified.";
                    }
                    if (!busy) render(null);
                });
            }
            @Override public void onError(String message) {
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    requestLoading = false;
                    developmentRequest = null;
                    clearPreparationReview();
                    requestError = message;
                    if (!busy) render(null);
                });
            }
        };
    }

    private void loadProduct(String kind, String identity) {
        if (isFinishing() || isDestroyed()) return;
        if (busy) {
            Toast.makeText(this, "A protected request is already in progress.", Toast.LENGTH_SHORT).show();
            return;
        }
        if ("prepare".equals(kind) && requestLoading) {
            Toast.makeText(this, "Wait for request identity verification before reviewing preparation.", Toast.LENGTH_SHORT).show();
            return;
        }
        // Observation uses its own flag. This read queues behind it rather than dropping the tap.
        busy = true; productLoading = true; productPreview = null; productError = null;
        productKind = kind; productIdentity = identity; focusPreview = true;
        render(null);
        AutonomyClient.Callback callback = (value, error) -> {
            busy = false; productLoading = false;
            if (isFinishing() || isDestroyed()) return;
            productPreview = value; productError = error; focusPreview = true; render(null);
        };
        try {
            if (kind.equals("prepare")) client.preparation(Integer.parseInt(identity), callback);
            else if (kind.equals("activation")) client.activation(identity, callback);
            else if (kind.equals("proposal")) client.proposal(identity, callback);
            else callback.done(null, "Invalid protected review type.");
        } catch (IllegalArgumentException invalid) {
            callback.done(null, "Invalid protected request identity. No approval was submitted.");
        }
    }

    private void renderProductPreview() {
        if (productLoading) {
            previewAnchor = heading("Loading review");
            text("Loading " + productKind + " review. No approval is being submitted.");
            return;
        }
        if (productError != null) {
            previewAnchor = heading("Review needs attention");
            text("The review could not be confirmed. Check the recorded status before continuing.");
            disclosure("Review error details", () -> text(productError));
            button("Check review status", () -> loadProduct(productKind, productIdentity));
            return;
        }
        if (productPreview == null) return;
        previewAnchor = heading(ImprovementLabels.reviewTitle(productKind));
        if (productPreview.optInt("version") != 3 || !"ready".equals(productPreview.optString("status"))) {
            text("No authorization is available: " + productPreview.optString("reason", "protected service unavailable"));
            return;
        }
        JSONObject request = productPreview.optJSONObject("request");
        try {
            if (productKind.equals("prepare")) {
                AutonomyControl.preparationFields(request);
                if (!matchesPreparation(request))
                    throw new IllegalArgumentException("candidate changed");
                text(request.getString("goal"));
                text("Affected files: " + request.getJSONArray("allowed_paths"));
                limits(request);
                text("Preparing the plan does not start paid work. Approval and start are separate steps.");
                disclosure("Exact preparation review", () -> exactDetails("Original preparation envelope", request));
                button("Prepare this plan", () -> confirmProduct(request));
            } else if (productKind.equals("activation")) {
                AutonomyControl.activationFields(request);
                if (!productIdentity.equals(request.getString("task_id"))) throw new IllegalArgumentException("task changed");
                text("Approval verified. Starting is a separate decision and applies only to this approved task.");
                disclosure("Exact start review", () -> exactDetails("Original activation envelope", request));
                button("Start approved work", () -> confirmProduct(request));
            } else {
                renderProposal(productPreview, request);
            }
        } catch (Exception invalid) {
            text("The protected preview is expired, changed or incomplete. Refresh it before continuing.");
        }
    }

    private void renderProposal(JSONObject preview, JSONObject request) throws Exception {
        // Validation includes the actual displayed diff; server claims alone never enable signing.
        JSONObject proposal = DevelopmentProposal.verified(preview, productIdentity);
        text("Changes are ready for your review.");
        text("Affected files: " + proposal.getJSONArray("allowed_paths"));
        text("Provider calls: " + proposal.getInt("provider_calls") + "\nRecorded provider cost estimate: $"
            + proposal.get("cost_usd") + "\nThis estimate is not confirmed billing.");
        disclosure("Check results and exact changes", () -> {
            heading("Check results");
            text(proposal.optJSONArray("checks").toString());
            heading("Exact changes");
            TextView diff = text(proposal.optString("diff"));
            diff.setTextIsSelectable(true); diff.setTypeface(Typeface.MONOSPACE); diff.setTextSize(14);
            exactDetails("Complete proposal evidence", proposal);
        });
        disclosure("Exact publication review", () -> exactDetails("Original publication envelope", request));
        JSONObject handoff = preview.optJSONObject("handoff");
        if (handoff != null) {
            disclosure("Publication receipt", () -> exactDetails("Recorded publication", handoff));
            String url = DevelopmentProposal.verifiedPullRequestUrl(proposal, handoff);
            if (url != null) {
                heading("Sent for review");
                text("Pull request #" + handoff.getInt("number") + ". No update has been installed.");
                button("Open pull request", () -> startActivity(new android.content.Intent(
                    android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url))));
            }
            else text("Publication is pending or needs reconciliation. Do not submit another approval; refresh to reconcile its recorded result.");
            return;
        }
        if (request == null) { text("PR publication is not configured. The proposal remains available for review."); return; }
        AutonomyControl.integrationFields(request);
        if (!DevelopmentProposal.matchesApproval(proposal, request)) throw new IllegalArgumentException("proposal changed");
        text("Send only these reviewed changes as a draft pull request. This does not merge code or install an update.");
        button("Send for review", () -> confirmProduct(request));
    }

    private boolean matchesPreparation(JSONObject request) throws Exception {
        return developmentRequest != null
            && "ready".equals(developmentRequest.optString("status"))
            && Integer.toString(request.getInt("candidate_id")).equals(productIdentity)
            && request.getInt("candidate_id") == developmentRequest.getInt("candidate_id")
            && request.getString("source_sha").equals(developmentRequest.getString("source_sha"))
            && request.getString("evidence_sha256").equals(developmentRequest.getString("evidence_sha256"))
            && request.getJSONArray("allowed_paths").toString().equals(developmentRequest.getJSONArray("affected_files").toString());
    }

    private void confirmProduct(JSONObject request) {
        if (busy) return;
        String kind = productKind;
        String title = kind.equals("prepare") ? "Prepare this plan?"
            : kind.equals("activation") ? "Start approved work?" : "Send these changes for review?";
        String explanation = kind.equals("prepare") ? "Save this reviewed plan and its limits. This does not start paid work. Approving the work and starting it are separate decisions."
            : kind.equals("activation") ? "Start only this approved task, within its approved scope, cost and time limits. This does not approve publishing or installing the changes."
            : "Send only these reviewed changes and check results as a draft pull request. This does not merge code or install an update.";
        new AlertDialog.Builder(this).setTitle(title).setMessage(explanation)
            .setNegativeButton("Cancel", null).setPositiveButton("Confirm", (dialog, which) -> {
                if (busy || !kind.equals(productKind) || productPreview == null
                    || productPreview.optJSONObject("request") != request) return;
                if ("prepare".equals(kind)) {
                    try {
                        if (requestLoading || !matchesPreparation(request))
                            throw new IllegalArgumentException("candidate changed");
                    } catch (Exception invalid) {
                        Toast.makeText(this, "Request changed or could not be verified. Review it again.", Toast.LENGTH_LONG).show();
                        return;
                    }
                }
                busy = true;
                AutonomyClient.Callback callback = (result, error) -> {
                    busy = false; productPreview = null; productError = null;
                    if (isFinishing() || isDestroyed()) return;
                    new AlertDialog.Builder(this).setMessage(error == null
                        ? "Request acknowledged. Checking the recorded result." : error)
                        .setPositiveButton("OK", null).show();
                    refresh();
                };
                if (kind.equals("prepare")) client.prepare(request, callback);
                else if (kind.equals("activation")) client.activate(request, callback);
                else client.publish(request, callback);
            }).show();
    }

    private void enrollment() {
        try {
            JSONObject request = AutonomyControl.enrollment();
            new AlertDialog.Builder(this).setTitle("Your phone's operator identity")
                .setMessage("Fingerprint:\n" + request.getString("key_id")
                    + "\n\nCompare this exact fingerprint during the local computer enrollment. "
                    + "Only the public request is copied. Your private key stays in Android Keystore. "
                    + "Copying this request does not enable controls or resume development.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Copy public request", (dialog, which) -> {
                    ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                    clipboard.setPrimaryClip(ClipData.newPlainText("Jarvis public operator enrollment", request.toString()));
                }).show();
        } catch (Exception unavailable) {
            new AlertDialog.Builder(this).setMessage("The phone's operator key is unavailable. Nothing was enrolled or enabled.")
                .setPositiveButton("OK", null).show();
        }
    }

    private void renderList(JSONArray items, String empty) {
        if (items == null || items.length() == 0) { text(empty); return; }
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item != null) { text(item.optString("title")); text(item.optString("result")); }
        }
    }

    private void confirm(String action) {
        if (state == null || busy) return;
        boolean stop = action.equals("stop");
        new AlertDialog.Builder(this).setTitle(stop ? "Stop development?" : "Resume autonomous development?")
            .setMessage(stop ? "Jarvis will continue working normally, but automatic research, development and updates will stop."
                : "This requires your enrolled operator identity. Observe-only mode will not start engineering work.")
            .setNegativeButton("Cancel", null).setPositiveButton(stop ? "Stop" : "Resume", (dialog, which) -> {
                if (busy || state == null) return;
                busy = true;
                client.control(action, state.optString("guardian_generation"), (result, error) -> {
                    busy = false;
                    if (isFinishing() || isDestroyed()) return;
                    if (error != null) new AlertDialog.Builder(this).setMessage(error).setPositiveButton("OK", null).show();
                    refresh(); // Never optimistically flip ACTIVE/STOPPED.
                });
            }).show();
    }

    private void renderDevelopmentTask(JSONObject task, boolean approvalAccepted) {
        long expires = task.optLong("expires_at", 0);
        if ("unavailable".equals(task.optString("status"))) {
            heading("Approval unavailable");
            text("The protected task publisher is unavailable. Refresh later; no approval is possible.");
            return;
        }
        if (!AutonomyControl.manualReview(task) && expires <= System.currentTimeMillis() / 1000) {
            heading("Approval expired");
            text("This development approval expired. Refresh for a new task; no approval is possible.");
            return;
        }
        if (!AutonomyPresentation.developmentApprovalAvailable(task)) {
            heading("Approval blocked");
            text("The task envelope is incomplete or outside the signed approval policy. No approval is possible.");
            return;
        }
        heading("Review before approving");
        text(task.optString("goal", "A bounded development task is waiting for your review."));
        text("Affected files: " + task.optJSONArray("allowed_paths"));
        limits(task);
        text(AutonomyControl.reviewDeadlineLabel(task));
        disclosure("Exact approval review", () -> exactDetails("Original development envelope", task));
        if (approvalAccepted) text("The protected broker has verified this development approval. Activation remains separate.");
        else button("Approve this work", () -> confirmDevelopment(task));
    }

    private void confirmDevelopment(JSONObject task) {
        if (state == null || busy || !AutonomyPresentation.developmentApprovalAvailable(task)) return;
        new AlertDialog.Builder(this).setTitle("Approve this work?")
            .setMessage("Approve only the goal, affected files, model, maximum cost and time limit you reviewed. "
                + "This does not start the work. Starting requires a separate confirmation.")
            .setNegativeButton("Cancel", null).setPositiveButton("Approve this work", (dialog, which) -> {
                if (busy || state == null || state.optJSONObject("development_task") != task
                    || !AutonomyPresentation.developmentApprovalAvailable(task)) return;
                busy = true;
                client.approveDevelopment(task, (result, error) -> {
                    busy = false;
                    if (isFinishing() || isDestroyed()) return;
                    new AlertDialog.Builder(this)
                        .setMessage(error == null ? "Approval submitted. Starting the work is a separate step." : error)
                        .setPositiveButton("OK", null).show();
                    refresh();
                });
            }).show();
    }

    private void limits(JSONObject value) {
        text("Maximum cost: $" + value.optString("max_cost_usd")
            + "\nMaximum provider calls: " + value.optInt("max_calls")
            + "\nMaximum execution time: " + value.optInt("deadline_seconds") + " seconds");
    }

    private void exactDetails(String label, JSONObject value) {
        heading(label);
        TextView details = text(value == null ? "No record available" : value.toString());
        details.setTextIsSelectable(true);
        details.setTypeface(Typeface.MONOSPACE);
        details.setTextSize(14);
    }

    private void disclosure(String label, Runnable body) {
        disclosure(label, label, body);
    }

    private void disclosure(String key, String label, Runnable body) {
        LinearLayout parent = content;
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        int padding = JarvisUi.dp(this, 12);
        panel.setPadding(padding, padding, padding, padding);
        panel.setBackground(JarvisUi.rounded(this, JarvisUi.SOFT, JarvisUi.RADIUS_SMALL, 1, JarvisUi.LINE));
        panel.setVisibility(expanded.contains(key) ? View.VISIBLE : View.GONE);
        Button toggle = button(label, () -> {
            boolean open = panel.getVisibility() != View.VISIBLE;
            panel.setVisibility(open ? View.VISIBLE : View.GONE);
            if (open) expanded.add(key); else expanded.remove(key);
        });
        toggle.setStateDescription(expanded.contains(key) ? "Expanded" : "Collapsed");
        toggle.setOnClickListener(v -> {
            boolean open = panel.getVisibility() != View.VISIBLE;
            panel.setVisibility(open ? View.VISIBLE : View.GONE);
            if (open) expanded.add(key); else expanded.remove(key);
            toggle.setStateDescription(open ? "Expanded" : "Collapsed");
        });
        parent.addView(panel, new LinearLayout.LayoutParams(-1, -2));
        content = panel;
        try { body.run(); } finally { content = parent; }
    }

    private TextView text(String value) {
        TextView view = JarvisUi.text(this, value, 16, JarvisUi.BLACK);
        int gap = JarvisUi.dp(this, 8);
        view.setPadding(0, gap, 0, gap); content.addView(view); return view;
    }
    private TextView heading(String value) {
        TextView view = text(value); view.setTypeface(null, Typeface.BOLD);
        view.setTextSize(20); view.setAccessibilityHeading(true); return view;
    }
    private Button button(String value, Runnable action) {
        Button view = new Button(this); view.setText(value);
        boolean primary = value.equals("Approve") || !primaryShown && (value.equals("Review plan") || value.equals("Approve this work")
            || value.equals("Start approved work") || value.equals("Send for review") || value.equals("Prepare this plan")
            || value.equals("Review changes") || value.equals("Review start") || value.equals("Ask Jarvis to check the source")
            || (value.equals("Request an improvement") && developmentRequest == null));
        if (primary) primaryShown = true;
        JarvisUi.styleButton(view, primary);
        if (value.equals("Stop development")) view.setTextColor(JarvisUi.DANGER);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.setMargins(0, JarvisUi.dp(this, 6), 0, JarvisUi.dp(this, 6));
        view.setOnClickListener(v -> action.run()); content.addView(view, params);
        return view;
    }
}
