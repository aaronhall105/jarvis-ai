package com.aaron.jarvisvoice;

import android.os.Handler;
import android.os.Looper;
import java.util.List;
import java.util.concurrent.TimeUnit;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import org.json.JSONObject;

/** Uses existing Developer endpoint/auth settings; no new shared resume secret. */
final class AutonomyClient implements AutoCloseable {
    interface Callback { void done(JSONObject state, String error); }
    private final OkHttpClient http = new OkHttpClient.Builder()
        .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
        .callTimeout(20, TimeUnit.SECONDS).build();
    private final AutonomyWorkQueue work = new AutonomyWorkQueue(() -> {
        // TLS cancellation/close may perform I/O: never execute it on the UI thread.
        try { http.dispatcher().cancelAll(); }
        finally {
            try { http.connectionPool().evictAll(); }
            finally { http.dispatcher().executorService().shutdown(); }
        }
    });
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SecureStore store;
    AutonomyClient(SecureStore store) { this.store = store; }

    void status(Callback callback) { request("", null, callback); }

    void observe(Callback callback) { request("/observe", new JSONObject(), callback); }

    void improvements(int offset, Callback callback) {
        if (offset < 0 || offset > 100000) { deliver(callback, null, "Invalid improvement page."); return; }
        request("/improvements?limit=5&offset=" + offset, null, callback);
    }

    void preparation(int candidateId, Callback callback) {
        if (candidateId < 1) { deliver(callback, null, "Invalid candidate identity."); return; }
        request("/development/prepare/" + candidateId, null, callback);
    }

    void activation(String taskId, Callback callback) { taskPreview("activation", taskId, callback); }
    void proposal(String taskId, Callback callback) { taskPreview("proposal", taskId, callback); }

    private void taskPreview(String kind, String taskId, Callback callback) {
        try { DevelopmentRequestStore.requireId(taskId); request("/development/" + kind + "/" + taskId, null, callback); }
        catch (IllegalArgumentException invalid) { deliver(callback, null, "Invalid protected task identity."); }
    }

    void prepare(JSONObject request, Callback callback) { signedProduct("/development/start", request, callback); }
    void activate(JSONObject request, Callback callback) { signedProduct("/development/activate", request, callback); }
    void publish(JSONObject request, Callback callback) { signedProduct("/development/publish", request, callback); }

    void approveImprovement(JSONObject offer, ImprovementApprovalStore approvals, Callback callback) {
        work.execute(() -> {
            JSONObject signed;
            boolean reserved = false;
            try {
                BoundedImprovementRequest.fields(offer, System.currentTimeMillis() / 1000);
                approvals.reserve(offer);
                reserved = true;
                signed = AutonomyControl.signedImprovement(offer);
                approvals.signed(offer, signed);
            } catch (Exception invalid) {
                if (reserved) { try { approvals.signingFailed(offer); } catch (Exception ignored) { /* Fail closed. */ } }
                deliver(callback, null, "Approval was not sent. Check status before trying again.");
                return;
            }
            // One transport attempt. Saved intent survives a lost response or app restart.
            execute("/improvements/approve", signed, callback);
        });
    }

    private void signedProduct(String path, JSONObject request, Callback callback) {
        work.execute(() -> {
            try {
                JSONObject signed = switch (path) {
                    case "/development/start" -> AutonomyControl.signedPreparation(request);
                    case "/development/activate" -> AutonomyControl.signedActivation(request);
                    case "/development/publish" -> AutonomyControl.signedIntegration(request);
                    default -> throw new IllegalArgumentException("Unsupported authority");
                };
                execute(path, signed, callback);
            } catch (Exception invalid) {
                deliver(callback, null, "The protected request is expired or invalid. Refresh before confirming again.");
            }
        });
    }

    void control(String action, String generation, Callback callback) {
        work.execute(() -> {
            try { execute("/control", AutonomyControl.signed(action, generation), callback); }
            catch (Exception ignored) { deliver(callback, null, "Operator authorization is not available."); }
        });
    }

    void approveDevelopment(JSONObject task, Callback callback) {
        work.execute(() -> {
            try { execute("/control", AutonomyControl.signedDevelopment(task), callback); }
            catch (Exception ignored) {
                deliver(callback, null, "The development approval could not be created. Nothing was authorized.");
            }
        });
    }

    private void request(String path, JSONObject body, Callback callback) {
        work.execute(() -> execute(path, body, callback));
    }

    private void execute(String path, JSONObject body, Callback callback) {
        List<String> endpoints = DeveloperEndpointPolicy.order(false, store.developerUrl(), store.remoteDeveloperUrl());
        if (store.developerToken().isBlank()) {
            deliver(callback, null, "Connect Developer Mode in Settings first."); return;
        }
        for (String endpoint : endpoints) {
            if (work.isClosed()) return;
            try {
                Request.Builder builder = new Request.Builder().url(endpoint + "/api/autonomy" + path)
                    .header("Authorization", "Bearer " + store.developerToken());
                Request request = (body == null ? builder.get() : builder.post(
                    RequestBody.create(body.toString(), MediaType.get("application/json")))).build();
                try (Response response = http.newCall(request).execute()) {
                    if (response.code() == 410) {
                        deliver(callback, null, "This development approval expired. Refresh for a new task."); return;
                    }
                    if (response.code() == 401) {
                        deliver(callback, null, "Developer authentication is required. Check the existing connection settings."); return;
                    }
                    if (response.code() == 403) {
                        deliver(callback, null, "Development approval was rejected. No state change was confirmed."); return;
                    }
                    if (response.code() == 409) {
                        deliver(callback, null, "Protected state changed or this request was already used. Refresh its recorded result."); return;
                    }
                    if (response.code() == 503 && !AutonomyPresentation.retryHttpFailure(path)) {
                        deliver(callback, null, "Protected operator service is unavailable. No approval confirmation was received; refresh before retrying."); return;
                    }
                    if (!response.isSuccessful() || response.body() == null) {
                        if (!AutonomyPresentation.retryHttpFailure(path)) {
                            deliver(callback, null, "Control outcome is unknown. Refresh status before trying again."); return;
                        }
                        continue;
                    }
                    okio.BufferedSource source = response.body().source();
                    if (source.request(262145)) throw new IllegalStateException("Response too large");
                    String text = source.readUtf8();
                    JSONObject result = new JSONObject(text);
                    if (path.startsWith("/development/") && body != null
                        && !AutonomyPresentation.productAcknowledged(path, body, result)) {
                        deliver(callback, null, "Protected confirmation did not match this request. Refresh its recorded state before continuing."); return;
                    }
                    if ("/improvements/approve".equals(path) && body != null
                        && !body.optString("request_id").equals(result.optString("grant_id"))) {
                        deliver(callback, null, "Approval confirmation did not match. Check status before continuing."); return;
                    }
                    deliver(callback, result, null); return;
                }
            } catch (Exception ignored) {
                // No tokens, response bodies, host errors or URLs are logged.
                if (!AutonomyPresentation.retryHttpFailure(path)) {
                    deliver(callback, null, "Control outcome is unknown. Refresh status before trying again."); return;
                }
            }
        }
        deliver(callback, null, path.startsWith("/development/") && body == null
            ? "The protected review is unavailable. This read-only request did not submit an approval."
            : "Development observation is not available yet. Jarvis is still running normally.");
    }

    private void deliver(Callback callback, JSONObject body, String error) {
        if (work.isClosed()) return;
        main.post(() -> { if (!work.isClosed()) callback.done(body, error); });
    }
    @Override public void close() {
        work.close();
        main.removeCallbacksAndMessages(null);
    }
}
