package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;

/** Snapshot for Owner review. Only item text can leave this app. */
final class FoodList {
    private final List<String> names = new ArrayList<>();
    private final List<String> ids = new ArrayList<>();

    static FoodList read(JSONObject snapshot) {
        JSONArray items = snapshot.optJSONArray("shared"), keys = snapshot.optJSONArray("ids");
        if (items == null || keys == null || items.length() == 0 ||
                items.length() > 100 || items.length() != keys.length()) return null;
        FoodList result = new FoodList();
        HashSet<String> seen = new HashSet<>();
        for (int i = 0; i < items.length(); i++) {
            if (!(items.opt(i) instanceof String name) || name.isBlank() || name.length() > 160
                    || name.matches("(?s).*[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}].*")
                    || !(keys.opt(i) instanceof String id) || id.isBlank() || !seen.add(id)) return null;
            result.names.add(name);
            result.ids.add(id);
        }
        return result;
    }

    JSONArray items() { return new JSONArray(names); }
    String text() { return String.join("\n", names); }

    boolean matches(FoodList current) {
        return current != null && ids.equals(current.ids) && names.equals(current.names);
    }
}
