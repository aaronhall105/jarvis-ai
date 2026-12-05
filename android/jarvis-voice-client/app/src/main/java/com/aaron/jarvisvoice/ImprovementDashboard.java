package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;

/** Read-only discovery presentation. A finding, label or boolean grants no authority. */
final class ImprovementDashboard {
    static final int PAGE_SIZE = 5;
    private ImprovementDashboard() {}

    static String coverage(JSONObject page) {
        JSONArray areas = page == null ? null : page.optJSONArray("coverage");
        if (areas == null || areas.length() == 0) return "Research status is not available yet.";
        int checked = 0, partial = 0, active = 0;
        for (int i = 0; i < areas.length(); i++) {
            JSONObject area = areas.optJSONObject(i);
            if (area == null) continue;
            String status = area.optString("state");
            if ("reviewed".equals(status)) checked++;
            if ("partial".equals(status) || "unavailable".equals(status) || "no_sources".equals(status)) partial++;
            if ("reviewing".equals(status)) active++;
        }
        if (active > 0) return "Reviewing " + active + " area" + (active == 1 ? "" : "s") + ". Other improvements can keep moving.";
        return checked + " of " + areas.length() + " areas reviewed"
            + (partial > 0 ? " · " + partial + " need more evidence" : "") + ".";
    }

    static String areaStatus(JSONObject area) {
        return switch (area.optString("state")) {
            case "reviewing" -> "Review in progress";
            case "reviewed" -> "Source review recorded";
            case "partial" -> "More files or evidence to review";
            case "unavailable" -> "Source unavailable; other reviews continue";
            case "no_sources" -> "No matching source available";
            case "interrupted" -> "Review interrupted; waiting for its next turn";
            default -> "No review recorded yet";
        };
    }

    static String findingStatus(JSONObject item) {
        return switch (item.optString("state")) {
            case "active", "running" -> "Work in progress";
            case "failed" -> "Needs attention; other improvements can continue";
            case "blocked", "reconciliation_required" -> "Paused while its status is checked";
            case "rejected" -> "Not selected";
            default -> "Jarvis is checking what this would change and cost";
        };
    }

    static String title(JSONObject item) {
        JSONObject evidence = item.optJSONObject("evidence");
        return bounded(evidence == null ? "" : evidence.optString("title"), "Improvement under investigation");
    }

    static String benefit(JSONObject item) {
        JSONObject evidence = item.optJSONObject("evidence");
        return bounded(evidence == null ? "" : evidence.optString("benefit"), "Expected benefit is still being investigated.");
    }

    static String bounded(String text, String fallback) {
        if (text == null || text.isBlank()) return fallback;
        return text.length() <= 400 ? text : text.substring(0, 400) + "…";
    }
}
