package com.aaron.jarvisvoice;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONObject;

/** Per-improvement durable intent. Ambiguous transport never signs a replacement grant. */
final class ImprovementApprovalStore {
    private final SharedPreferences preferences;
    ImprovementApprovalStore(Context context) {
        preferences = context.getApplicationContext().getSharedPreferences(
            "jarvis_bounded_improvement_approvals_v1", Context.MODE_PRIVATE);
    }
    static String identity(JSONObject offer) throws Exception {
        String id = offer.getString("id");
        if (!id.matches("[0-9a-f]{64}")) throw new IllegalArgumentException();
        return id + ":" + offer.getInt("revision");
    }
    synchronized boolean pending(JSONObject offer) throws Exception {
        return preferences.contains(identity(offer));
    }
    synchronized void reserve(JSONObject offer) throws Exception {
        String id = identity(offer);
        if (preferences.contains(id)) throw new IllegalStateException("Check the existing approval status.");
        if (!preferences.edit().putString(id, offer.getJSONObject("request").getString("request_id")).commit())
            throw new IllegalStateException("Approval could not be saved.");
    }
    synchronized void signed(JSONObject offer, JSONObject body) throws Exception {
        if (!preferences.edit().putString(identity(offer) + ":envelope", body.toString()).commit())
            throw new IllegalStateException("Signed approval could not be saved.");
    }
    synchronized void signingFailed(JSONObject offer) throws Exception {
        // Used only before any transport was attempted.
        if (!preferences.edit().remove(identity(offer)).remove(identity(offer) + ":envelope").commit())
            throw new IllegalStateException("Approval status could not be saved.");
    }
}
