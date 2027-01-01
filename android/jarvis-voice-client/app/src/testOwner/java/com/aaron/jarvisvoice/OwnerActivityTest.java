package com.aaron.jarvisvoice;

import android.content.Intent;
import android.net.Uri;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.LooperMode;
import org.robolectric.android.controller.ActivityController;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.time.Duration;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
@LooperMode(LooperMode.Mode.PAUSED)
public class OwnerActivityTest {
    private static TextView find(View view, String text) {
        if (view instanceof TextView v && text.contentEquals(v.getText())) return v;
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView child = find(group.getChildAt(i), text);
                if (child != null) return child;
            }
        }
        return null;
    }

    // Inject synthetic in-memory UI state only. No real Keystore, device or Core.
    private static void showFixture(OwnerActivity screen) throws Exception {
        JSONObject row = new JSONObject().put("site", "example.test").put("user", "tester")
                .put("password", "test-only-value");
        Field field = OwnerActivity.class.getDeclaredField("data");
        field.setAccessible(true);
        field.set(screen, new JSONObject().put("entries", new JSONArray().put(row)));
        Method show = OwnerActivity.class.getDeclaredMethod("show", int.class);
        show.setAccessible(true);
        show.invoke(screen, 2);
        screen.onUserInteraction();
    }

    @Test public void callbackCannotUnlockOrAssertConnection() {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse("jarvis://integrations/google?status=success"));
        try (ActivityController<OwnerActivity> screen =
                     Robolectric.buildActivity(OwnerActivity.class, intent).setup()) {
            View page = screen.get().getWindow().getDecorView();
            assertNotNull(find(page, "Unlock Jarvis"));
            assertNull(find(page, "Accounts"));
            assertNotEquals(0, screen.get().getWindow().getAttributes().flags
                    & WindowManager.LayoutParams.FLAG_SECURE);
        }
    }

    @Test public void sensitiveFormIsNotRestoredWhenBackgrounded() throws Exception {
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            showFixture(screen.get());
            View page = screen.get().getWindow().getDecorView();
            assertNotNull(find(page, "example.test"));
            assertNull(find(page, "test-only-value"));
            find(page, "View or edit").performClick();
            assertTrue(find(page, "tester") instanceof EditText);
            assertFalse(find(page, "tester").isSaveEnabled());
            assertNull(find(page, "test-only-value"));
            screen.pause().stop().restart().start().resume();
            assertNull(find(page, "tester"));
            assertNotNull(find(page, "Unlock Jarvis"));
        }
    }

    @Test public void idleTimeoutRemovesContents() throws Exception {
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            showFixture(screen.get());
            View page = screen.get().getWindow().getDecorView();
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(91));
            assertNull(find(page, "example.test"));
            assertNotNull(find(page, "Unlock Jarvis"));
        }
    }

    @Test public void navigationNeedsNoConnectionForLocalPasswords() throws Exception {
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            showFixture(screen.get());
            View page = screen.get().getWindow().getDecorView();
            find(page, "Accounts").performClick();
            assertNotNull(find(page, "Set up connection"));
            find(page, "Approvals").performClick();
            assertNull(find(page, "Accept request"));
            find(page, "Passwords").performClick();
            find(page, "Add a password").performClick();
            assertNotNull(find(page, "Save password"));
            find(page, "Lock").performClick();
            assertNotNull(find(page, "Unlock Jarvis"));
        }
    }

    @Test public void shoppingScreenAndUpdaterAreReachableWithoutHomeControls() throws Exception {
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            View root = screen.get().getWindow().getDecorView();
            assertNotNull(find(root, "Open Jarvis updates"));
            assertNull(find(root, "Use standard Jarvis"));
            showFixture(screen.get());
            find(root, "Shopping").performClick();
            assertNotNull(find(root, "Set up connection"));
            Method render = OwnerActivity.class.getDeclaredMethod("shopping", JSONObject.class);
            render.setAccessible(true);
            render.invoke(screen.get(), new JSONObject().put("shared", new JSONArray().put("Fruit"))
                    .put("tesco", new JSONObject().put("state", "approved").put("items", new JSONArray().put("Milk"))));
            assertNotNull(find(root, "•  Fruit"));
            assertNotNull(find(root, "•  Milk"));
            assertNotNull(find(root, "List approved. No order placed."));
            find(root, "Lock").performClick();
            assertNull(find(root, "•  Fruit"));
        }
    }

    @Test public void inviteCannotUnlockTheApp() {
        Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse("jarvis://owner/connect?origin=untrusted"));
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class, i).setup()) {
            View root = screen.get().getWindow().getDecorView();
            assertNotNull(find(root, "Unlock Jarvis"));
            assertNull(find(root, "Connect this phone"));
            assertNull(screen.get().getIntent().getData());
        }
    }

    @Test public void forgetPreventsLegacyReconnectOnUnlock() throws Exception {
        try (ActivityController<OwnerActivity> screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            showFixture(owner);
            Field state = OwnerActivity.class.getDeclaredField("data");
            state.setAccessible(true);
            ((JSONObject) state.get(owner)).put("ignoreLegacy", true);
            View page = owner.getWindow().getDecorView();
            find(page, "Accounts").performClick();
            Method connect = OwnerActivity.class.getDeclaredMethod("connect");
            connect.setAccessible(true);
            connect.invoke(owner);
            assertNotNull(find(page, "Set up connection"));
            find(page, "Set up connection").performClick();
            assertNotNull(find(page, "Use saved mobile access"));
            assertNull(find(page, "Accept request"));
        }
    }
}
