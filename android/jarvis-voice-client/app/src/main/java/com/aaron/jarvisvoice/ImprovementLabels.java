package com.aaron.jarvisvoice;

import org.json.JSONObject;

/** UI wording only. Never use these labels to enable an action or infer authority. */
final class ImprovementLabels {
    private ImprovementLabels() {}

    static String requestStatus(String status) {
        switch (status) {
            case "ready": return "Plan ready to review";
            case "needs_review": return "Jarvis needs to check what should change";
            default: return "Needs attention. Check the latest status";
        }
    }

    static String status(JSONObject lifecycle) {
        if (lifecycle == null) return "Check the latest development status";
        switch (lifecycle.optString("status")) {
            case "idle": return "No development task recorded";
            case "pending": return "Plan awaiting review";
            case "approval_requested": return lifecycle.optBoolean("approval_accepted")
                ? "Approved. Review before starting" : "Ready for your approval";
            case "running": return "Jarvis is working on your improvement";
            case "review_pending": return "Checking the changes";
            case "review_required": return lifecycle.optBoolean("proposal_available")
                ? "Changes ready for your review" : "Needs attention. Check the latest status";
            case "failed": return "This improvement did not pass the checks";
            default: return "Needs attention. Check the latest status";
        }
    }

    static String reviewTitle(String kind) {
        if ("prepare".equals(kind)) return "Review the plan";
        if ("activation".equals(kind)) return "Review before starting";
        return "Review the changes";
    }
}
