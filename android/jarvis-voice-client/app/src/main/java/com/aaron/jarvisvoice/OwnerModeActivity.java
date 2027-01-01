package com.aaron.jarvisvoice;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;

/** Optional launcher destination in the signed, update-capable application. */
public final class OwnerModeActivity extends OwnerActivity {
    private static final String PREFS = "jarvis_launcher";
    private static final String OWNER = "owner_mode";

    static boolean enabled(Context context) {
        return context.getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean(OWNER, false);
    }

    static void select(Activity from, boolean owner) {
        from.getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean(OWNER, owner).apply();
        from.startActivity(new Intent(from, owner ? OwnerModeActivity.class : HomeActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
    }

    static boolean redirect(Activity from, boolean providerReturn) {
        if (!enabled(from)) return false;
        Intent open = new Intent(from, OwnerModeActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        // Do not forward caller-controlled extras, callback URLs or credentials.
        if (providerReturn) open.setAction(Intent.ACTION_VIEW);
        from.startActivity(open);
        from.finish();
        return true;
    }

    @Override protected void addAppActions() {
        addAppAction("Open Jarvis updates", () -> startActivity(new Intent(this, UpdatesActivity.class)));
        addAppAction("Use standard Jarvis", () -> select(this, false));
    }
}
