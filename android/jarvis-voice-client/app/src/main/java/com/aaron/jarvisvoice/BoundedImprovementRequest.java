package com.aaron.jarvisvoice;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONObject;

/** Local validation of the exact displayed, bounded contract. It grants no authority. */
final class BoundedImprovementRequest {
    private BoundedImprovementRequest() {}
    static final String DOMAIN = "jarvis-bounded-improvement-grant-v1\n";
    static String domain(JSONObject request) throws Exception {
        return request.getInt("version") == 2 ? "jarvis-bounded-improvement-grant-v2\n" : DOMAIN;
    }
    private static final String ROOT = "android/jarvis-voice-client/";
    private static final Set<String> FIELDS = Set.of("version", "action", "request_id", "task_id",
        "improvement_id", "revision", "offer_sha256", "source_sha", "allowed_paths", "profile",
        "provider", "model", "max_calls", "max_input_tokens", "max_output_tokens",
        "max_cost_microusd", "deadline_seconds", "policy_sha256", "revocation_epoch",
        "expires_at", "operations", "destination");
    private static final Set<String> PHONE = Set.of(
        ROOT + "app/src/main/java/com/aaron/jarvisvoice/ChatTextFormatter.java",
        ROOT + "app/src/main/java/com/aaron/jarvisvoice/TaskPresentation.java",
        ROOT + "app/src/main/res/values/colors.xml", ROOT + "app/src/main/res/values/styles.xml");
    private static final Set<String> WATCH = Set.of(ROOT + "wear/src/main/res/values/colors.xml",
        ROOT + "wear/src/main/res/values/styles.xml", ROOT + "wear/src/main/res/values/strings.xml");

    static boolean isMobilePresentationPath(String path) { return PHONE.contains(path) || WATCH.contains(path); }

    static TreeMap<String, Object> fields(JSONObject offer, long now) throws Exception {
        JSONObject request = offer.getJSONObject("request"), detail = offer.getJSONObject("detail");
        Set<String> expected = new HashSet<>(FIELDS);
        number(request, "version", 1, 2);
        if (request.getInt("version") == 2) {
            expected.add("verification_seconds");
            number(request, "verification_seconds", 1, 300);
            if (!Set.of("android-presentation-v1", "watch-presentation-v1").contains(request.getString("profile"))) fail();
        }
        if (!"available".equals(offer.getString("state")) || !keys(request).equals(expected)) fail();
        TreeMap<String, Object> fields = new TreeMap<>();
        for (String name : expected) fields.put(name, request.get(name));
        number(request, "revision", 1, 1000000);
        number(request, "max_calls", 1, 4);
        number(request, "max_input_tokens", 1, 32768);
        number(request, "max_output_tokens", 1, 8192);
        number(request, "max_cost_microusd", 1, 1000000);
        number(request, "deadline_seconds", 1, 120);
        number(request, "expires_at", now + 1, now + 86400);
        if (!request.getString("improvement_id").equals(offer.getString("id"))
            || request.getLong("revision") != offer.getLong("revision")) fail();
        for (String name : Set.of("request_id", "task_id", "revocation_epoch")) {
            String value = request.getString(name);
            if (!UUID.fromString(value).toString().equals(value)) fail();
        }
        for (String name : Set.of("improvement_id", "offer_sha256", "policy_sha256"))
            if (!request.getString(name).matches("[0-9a-f]{64}")) fail();
        if (!request.getString("source_sha").matches("[0-9a-f]{40}")
            || !request.getString("model").matches("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
            || !"implement_improvement".equals(request.getString("action"))
            || !"openai".equals(request.getString("provider"))
            || !"protected_local_result".equals(request.getString("destination"))) fail();
        JSONArray operations = request.getJSONArray("operations");
        String[] required = {"prepare", "code", "test", "independent_verify", "prepare_result"};
        if (operations.length() != required.length) fail();
        for (int i = 0; i < required.length; i++) if (!required[i].equals(operations.get(i))) fail();
        JSONArray paths = request.getJSONArray("allowed_paths");
        if (paths.length() < 1 || paths.length() > 8) fail();
        Set<String> unique = new HashSet<>();
        for (int i = 0; i < paths.length(); i++) {
            String path = paths.getString(i);
            boolean valid = switch (request.getString("profile")) {
                case "python-v1" -> !path.startsWith("android/") && AutonomyControl.isCanonicalEditablePath(path);
                case "android-presentation-v1" -> PHONE.contains(path);
                case "watch-presentation-v1" -> WATCH.contains(path);
                default -> false;
            };
            if (!valid || !unique.add(path)) fail();
        }
        if (!keys(detail).equals(Set.of("title", "benefit", "goal", "acceptance"))) fail();
        TreeMap<String, Object> displayed = new TreeMap<>();
        for (String name : Set.of("title", "benefit", "goal")) {
            String value = detail.getString(name);
            if (value.length() < 3 || value.length() > 2000) fail();
            displayed.put(name, value);
        }
        JSONArray criteria = detail.getJSONArray("acceptance");
        if (criteria.length() < 1 || criteria.length() > 8) fail();
        for (int i = 0; i < criteria.length(); i++) {
            String value = criteria.getString(i);
            if (value.length() < 3 || value.length() > 400) fail();
        }
        displayed.put("acceptance", criteria);
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(
            AutonomyControl.canonical(displayed).getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte value : hash) hex.append(String.format(java.util.Locale.ROOT, "%02x", value & 255));
        if (!hex.toString().equals(request.getString("offer_sha256"))) fail();
        return fields;
    }
    static String costLabel(long microDollars) {
        java.math.BigDecimal value = java.math.BigDecimal.valueOf(microDollars, 6).stripTrailingZeros();
        return "$" + value.setScale(Math.max(2, value.scale())).toPlainString();
    }

    private static Set<String> keys(JSONObject object) {
        Set<String> keys = new HashSet<>();
        java.util.Iterator<String> names = object.keys();
        while (names.hasNext()) keys.add(names.next());
        return keys;
    }
    private static void number(JSONObject request, String name, long min, long max) throws Exception {
        Object value = request.get(name);
        if (!(value instanceof Integer || value instanceof Long)
            || ((Number) value).longValue() < min || ((Number) value).longValue() > max) fail();
    }
    private static void fail() { throw new IllegalArgumentException("Invalid bounded improvement"); }
}
