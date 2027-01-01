package com.aaron.jarvisvoice;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import org.robolectric.android.controller.ActivityController;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class OwnerModeOtaTest {
    private static TextView find(View view, String label) {
        if (view instanceof TextView t && label.contentEquals(t.getText())) return t;
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView found = find(group.getChildAt(i), label);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static Intent next(Activity activity, Class<?> expected) {
        Intent intent = Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(intent);
        assertEquals(expected.getName(), intent.getComponent().getClassName());
        return intent;
    }

    @Test public void modeIsOptInAndReversibleWithoutUnlockingOrClearingData() {
        try (ActivityController<HomeActivity> home = Robolectric.buildActivity(HomeActivity.class).create()) {
            assertFalse(OwnerModeActivity.enabled(home.get()));
            find(home.get().getWindow().getDecorView(), "Owner mode").performClick();
            next(home.get(), OwnerModeActivity.class);
            assertTrue(OwnerModeActivity.enabled(home.get()));
        }
        try (ActivityController<HomeActivity> launcher = Robolectric.buildActivity(HomeActivity.class).create()) {
            assertTrue(launcher.get().isFinishing());
            next(launcher.get(), OwnerModeActivity.class);
        }
        try (ActivityController<OwnerModeActivity> owner = Robolectric.buildActivity(OwnerModeActivity.class).setup()) {
            View root = owner.get().getWindow().getDecorView();
            assertNotNull(find(root, "Unlock Jarvis"));
            assertNull(find(root, "Accept request"));
            find(root, "Use standard Jarvis").performClick();
            next(owner.get(), HomeActivity.class);
            assertFalse(OwnerModeActivity.enabled(owner.get()));
        }
    }

    @Test public void updaterRemainsReachableWithLockedVault() {
        try (ActivityController<OwnerModeActivity> owner = Robolectric.buildActivity(OwnerModeActivity.class).setup()) {
            find(owner.get().getWindow().getDecorView(), "Open Jarvis updates").performClick();
            next(owner.get(), UpdatesActivity.class);
        }
    }

    @Test public void providerReturnCannotForwardExternalArguments() {
        try (ActivityController<Activity> entry = Robolectric.buildActivity(Activity.class).setup()) {
            OwnerModeActivity.select(entry.get(), true);
        }
        Intent callback = new Intent(Intent.ACTION_VIEW, Uri.parse("jarvis://integrations/google?status=success"))
                .putExtra("decision", "accept");
        try (ActivityController<IntegrationsActivity> screen =
                     Robolectric.buildActivity(IntegrationsActivity.class, callback).create()) {
            Intent redirected = next(screen.get(), OwnerModeActivity.class);
            assertNull(redirected.getData());
            assertNull(redirected.getExtras());
            assertEquals(Intent.ACTION_VIEW, redirected.getAction());
        }
    }
}
