package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import okhttp3.HttpUrl;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;

/** Dedicated foreground-only transport. No cached approvals, alternate hosts or HTTP fallback. */
final class OwnerCore {
    private static final MediaType JSON = MediaType.get("application/json");
    private static final String MOBILE = "/api/integrations/mobile/";
    private final HttpUrl base;
    private final String token;
    private final OkHttpClient client;

    static HttpUrl origin(String value) {
        HttpUrl url = HttpUrl.parse(value);
        if (url == null || !url.isHttps() || !url.username().isEmpty() || !url.password().isEmpty()
                || !"/".equals(url.encodedPath()) || url.query() != null || url.fragment() != null
                || !value.matches("https://[^/?#@\\\\\\s]+/?")) throw new IllegalArgumentException();
        return url;
    }

    OwnerCore(String url, String token) {
        this(url, token, new OkHttpClient());
    }

    OwnerCore(String url, String token, OkHttpClient transport) {
        base = origin(url);
        if (!token.matches("[!-~]+")) throw new IllegalArgumentException();
        this.token = token;
        client = transport.newBuilder().retryOnConnectionFailure(false)
                .followRedirects(false).followSslRedirects(false)
                .readTimeout(27, TimeUnit.SECONDS).callTimeout(32, TimeUnit.SECONDS).build();
    }

    void cancel() {
        client.dispatcher().cancelAll();
    }

    private JSONObject request(String path, JSONObject data) throws Exception {
        Request.Builder builder = new Request.Builder().url(base.toString() + path.substring(1))
                .header("Authorization", "Bearer " + token)
                .header("Cache-Control", "no-store");
        if (data != null) {
            // Also prevent transparent replay on a server retry response.
            RequestBody body = RequestBody.create(data.toString(), JSON);
            builder.post(new RequestBody() {
                @Override public MediaType contentType() { return JSON; }
                @Override public boolean isOneShot() { return true; }
                @Override public long contentLength() throws IOException { return body.contentLength(); }
                @Override public void writeTo(okio.BufferedSink sink) throws IOException {
                    body.writeTo(sink);
                }
            });
        }
        try (Response response = client.newCall(builder.build()).execute()) {
            if (response.code() == 409 && data != null && path.startsWith(MOBILE)) throw new Changed();
            if (!response.isSuccessful() || response.body() == null) throw new IOException();
            return new JSONObject(response.body().string());
        }
    }

    JSONArray tasks() throws Exception {
        return request("/api/tasks?filter=WAITING_FOR_YOU&limit=250", null).getJSONArray("tasks");
    }

    JSONObject task(String id) throws Exception {
        if (!id.matches("[a-z_]+:[A-Za-z0-9_.:-]+")) throw new IllegalArgumentException();
        JSONObject value = request("/api/tasks/" + id, null);
        if (!id.equals(value.getString("task_id"))) throw new IOException();
        return value;
    }

    static String text(JSONObject object, String key) {
        return object.opt(key) instanceof String s ? s.trim() : "";
    }

    static boolean eligible(JSONObject t, boolean accept) {
        if (!"WAITING_FOR_YOU".equals(t.opt("status"))
                || !Boolean.TRUE.equals(t.opt("requires_user_action"))
                || !Boolean.TRUE.equals(t.opt(accept ? "can_confirm" : "can_decline"))
                || text(t, "title").isBlank()) return false;
        String id = t.optString("task_id");
        JSONObject meta = t.optJSONObject("metadata");
        if (meta == null || !id.matches("(interaction|agent_plan|executive):[A-Za-z0-9_.:-]+")) return false;
        if (id.startsWith("interaction:")) {
            return id.equals("interaction:" + meta.optString("interaction_id", ""))
                    && !text(t, "conversation_id").isBlank() && !text(t, "summary").isBlank();
        }
        JSONArray ids = meta.optJSONArray("confirmation_step_ids");
        String plan = text(meta, "plan_id");
        return !plan.isBlank() && (!id.startsWith("agent_plan:") || id.equals("agent_plan:" + plan))
                && ids != null && ids.length() == 1
                && !ids.optString(0, "").isBlank() && !step(t).isBlank();
    }

    static String step(JSONObject t) {
        JSONArray steps = t.optJSONArray("planned_steps");
        JSONObject meta = t.optJSONObject("metadata");
        JSONArray ids = meta == null ? null : meta.optJSONArray("confirmation_step_ids");
        if (steps == null || ids == null || ids.length() != 1) return "";
        String name = "";
        for (int i = 0; i < steps.length(); i++) {
            JSONObject s = steps.optJSONObject(i);
            if (s == null) return "";
            if (!"awaiting_approval".equals(text(s, "status"))) continue;
            if (!name.isEmpty() || !(ids.opt(0) instanceof String expected)
                    || !expected.equals(text(s, "step_id")) || text(s, "title").isBlank()) return "";
            name = text(s, "title");
        }
        return name;
    }

    static final class Changed extends Exception {}

    String decide(JSONObject reviewed, boolean accept, java.util.function.BooleanSupplier active)
            throws Exception {
        if (!eligible(reviewed, accept)) throw new Changed();
        String id = reviewed.getString("task_id");
        JSONObject fresh = task(id);
        if (!eligible(fresh, accept) || !fresh.toString().equals(reviewed.toString())
                || !active.getAsBoolean()) throw new Changed();
        JSONObject payload = new JSONObject();
        if (!accept) payload.put("request_id", UUID.randomUUID().toString());
        JSONObject result = request("/api/tasks/" + id + (accept ? "/confirm" : "/decline"), payload);
        if (!id.equals(result.getString("task_id")) || text(result, "status").isBlank()) throw new IOException();
        return result.getString("status").replace('_', ' ').toLowerCase(java.util.Locale.UK);
    }

    String foodLink(String ticket) throws Exception {
        if (!ticket.matches("[0-9a-f]{48}")) return null;
        try {
            String link = request(MOBILE + "shopping/food", new JSONObject().put("ticket", ticket))
                    .optString("landingUrl", "");
            return link.matches("https://graph[.]whisk[.]com/v1/lists/transfers/[a-f0-9]{32}/landing")
                    ? link : null;
        } catch (Changed stale) {
            throw stale;
        } catch (IOException unavailable) {
            return null;
        }
    }

    JSONObject shopping() throws Exception {
        JSONObject result = request(MOBILE + "shopping?editable=true", null);
        if (!result.has("shared") || !result.has("tesco")) throw new IOException();
        return result;
    }

    // Only the fixed private HTTPS viewer on the paired Core host is allowed.
    // Screen access stays in the URL fragment. The separate return proof stays in Jarvis.
    static String viewer(String origin, String screen) throws IOException {
        if (!OwnerRoute.supported(origin) || !screen.matches("[a-f0-9]{48}")) throw new IOException();
        return "https://" + OwnerCore.origin(origin).host() +
                ":18931/vnc.html#autoconnect=true&resize=scale&path=screen/" + screen;
    }

    JSONObject browser(String action, String proof) throws Exception {
        return browser(action, proof, (screen, claim) -> {}, () -> true);
    }

    JSONObject browser(String action, String proof,
                       java.util.function.BiConsumer<String,String> issued,
                       java.util.function.BooleanSupplier active) throws Exception {
        boolean change = action.equals("release") || action.equals("cancel");
        if ((!change && !action.equals("start") && !action.equals("status"))
                || (change ? !proof.matches("[a-f0-9]{48}") : !proof.isEmpty())) throw new IOException();
        String origin = base.toString().substring(0, base.toString().length() - 1);
        if (!OwnerRoute.supported(origin)) throw new IOException();
        JSONObject request = new JSONObject().put("action", action);
        if (change) request.put("proof", proof);
        JSONObject result = request(MOBILE + "shopping/tesco/session", request);
        if (action.equals("start") && result.optString("state").equals("starting")) {
            String secret = result.getString("proof");
            if (!secret.matches("[a-f0-9]{48}") || secret.equals(result.optString("screen"))) throw new IOException();
            String link = viewer(origin, result.getString("screen"));
            // A phone lock may interrupt polling. Keep only the owner's temporary handoff.
            issued.accept(link, secret);
            // Check readiness only. Never repeat a start or a return command.
            for (int n = 0; n < 32; n++) {
                Thread.sleep(750);
                if (!active.getAsBoolean()) throw new IOException();
                String current = browser("status", "").getString("state");
                if (current.equals("owner"))
                    return new JSONObject().put("state", current).put("proof", secret).put("viewer", link);
                if ("restricted".equals(current) || "stopped".equals(current))
                    return new JSONObject().put("state", current);
                if (!current.equals("starting")) break;
            }
            return new JSONObject().put("state","unavailable");
        }
        return new JSONObject().put("state",result.getString("state"));
    }

    // Bind an explicit shopping request to the ordered item IDs and labels.
    // Only a temporary digest survives the phone lock while the owner signs in.
    static String listKey(JSONObject snapshot) throws Exception {
        JSONArray items = snapshot.optJSONArray("shared"), ids = snapshot.optJSONArray("ids");
        if (items == null || ids == null || items.length() == 0 || items.length() > 10
                || items.length() != ids.length()) return null;
        java.util.HashSet<String> seen = new java.util.HashSet<>();
        for (int n = 0; n < items.length(); n++) {
            if (!(items.opt(n) instanceof String item) || item.isBlank()
                    || !(ids.opt(n) instanceof String id) || id.isBlank() || !seen.add(id)) return null;
        }
        byte[] input = new JSONArray().put(ids).put(items).toString()
                .getBytes(java.nio.charset.StandardCharsets.UTF_8);
        return java.util.Base64.getEncoder().encodeToString(
                java.security.MessageDigest.getInstance("SHA-256").digest(input));
    }

    String ticketAfterSignIn(String expected) throws Exception {
        if (expected == null) return null;
        for (int i = 0; i < 12; i++) {
            String state = browser("status", "").getString("state");
            if ("ready".equals(state)) {
                JSONObject snapshot = shopping();
                JSONObject basket = snapshot.optJSONObject("basket");
                if (!expected.equals(listKey(snapshot)) || !"ready".equals(snapshot.optString("browser"))
                        || basket == null || !"idle".equals(basket.optString("state"))) return null;
                String ticket = basket.optString("ticket", "");
                return ticket.matches("[a-f0-9]{48}") ? ticket : null;
            }
            if (!"checking".equals(state)) return null;
            Thread.sleep(500);
        }
        return null;
    }

    JSONObject prepareBasket(String ticket) throws Exception {
        if (!ticket.matches("[a-f0-9]{48}")) throw new IOException();
        JSONObject result = request(MOBILE + "shopping/tesco", new JSONObject().put("ticket", ticket));
        if (!"working".equals(result.optString("state"))) throw new IOException();
        return result;
    }

    JSONObject changeList(String operation, String uid, String previous, String name) throws Exception {
        JSONObject result = request(MOBILE + "shopping", new JSONObject().put("operation", operation)
                .put("uid", uid).put("previous", previous).put("name", name));
        result.getJSONArray("shared");
        result.getJSONArray("ids");
        return result;
    }

    JSONObject agenda(java.time.LocalDate day) throws Exception {
        JSONObject result = request(MOBILE + "calendar?day=" + day, null);
        if (!day.toString().equals(result.getString("day"))) throw new IOException();
        return result;
    }

    JSONObject month(java.time.LocalDate day) throws Exception {
        JSONObject result = request(MOBILE + "calendar?day=" + day + "&month=true", null);
        if (!day.toString().equals(result.getString("day"))) throw new IOException();
        return result;
    }

    JSONObject calendarStatus() throws Exception {
        try {
            JSONArray sources = agenda(java.time.LocalDate.now(java.time.ZoneId.of("Europe/London")))
                    .getJSONArray("sources");
            for (int i = 0; i < sources.length(); i++) {
                JSONObject source = sources.getJSONObject(i);
                if ("outlook".equals(source.optString("id"))) return source;
            }
        } catch (IOException | org.json.JSONException unavailable) {
            // Keep mail and Google visible. No sign-in prompt for transport errors.
        }
        return new JSONObject();
    }

    JSONObject createEvent(JSONObject event) throws Exception {
        JSONObject result = request(MOBILE + "calendar", event);
        result.getJSONArray("events");
        return result;
    }

    JSONArray providers() throws Exception {
        return request(MOBILE + "providers?refresh=false", null).getJSONArray("providers");
    }

    String start(String provider) throws Exception {
        return start(provider, false);
    }

    String start(String provider, boolean calendar) throws Exception {
        boolean google = "google".equals(provider);
        if (google && calendar) throw new IllegalArgumentException();
        if (!google && !"microsoft".equals(provider)) throw new IllegalArgumentException();
        JSONObject data = google ? new JSONObject().put("features", new JSONArray()
                .put("gmail_read").put("calendar_read").put("contacts_read"))
                : new JSONObject().put("connect", true);
        if (calendar) data.put("calendar", true);
        String url = request(MOBILE + provider + "/start", data).getString("authorization_url");
        if (!(google ? ProviderAuthorization.isGoogleAuthorizationUrl(url)
                : ProviderAuthorization.isMicrosoftAuthorizationUrl(url))
                || HttpUrl.get(url).port() != 443) throw new IOException();
        return url;
    }
}
