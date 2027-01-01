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

    @Test public void retailHandoffEncodesOnlyTheSelectedItem() {
        String item = "Tea & milk #3?next=untrusted";
        Uri url = OwnerActivity.search(true, item);
        assertEquals("https", url.getScheme());
        assertEquals("www.tesco.com", url.getHost());
        assertEquals(1, url.getQueryParameterNames().size());
        assertEquals(item, url.getQueryParameter("query"));
        Uri amazon = OwnerActivity.search(false, item);
        assertEquals("www.amazon.co.uk", amazon.getHost());
        assertEquals(item, amazon.getQueryParameter("k"));
    }

    @Test public void eventReviewRejectsSkippedAndRepeatedLocalTimes() {
        for (String value : new String[]{"2027-03-28T01:30", "2027-10-31T01:30"}) {
            assertThrows(IllegalArgumentException.class,
                    () -> OwnerActivity.londonTime(java.time.LocalDateTime.parse(value)));
        }
        assertEquals(3600, OwnerActivity.londonTime(
                java.time.LocalDateTime.parse("2027-05-01T09:15")).getOffset().getTotalSeconds());
    }

    @Test public void listAndAgendaRequireExplicitReview() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            showFixture(owner);
            View page = owner.getWindow().getDecorView();
            find(page, "Shopping").performClick();
            Method list = OwnerActivity.class.getDeclaredMethod("shopping", JSONObject.class);
            list.setAccessible(true);
            list.invoke(owner, new JSONObject().put("shared", new JSONArray().put("Biscuits"))
                    .put("ids", new JSONArray().put("a")));
            assertNotNull(find(page, "Order shopping"));
            find(page, "Biscuits").performClick();
            assertNotNull(find(page, "Save changes"));
            assertNotNull(find(page, "Mark as bought"));
            assertNotNull(find(page, "Remove item"));
            find(page, "Calendar").performClick();
            Method agenda = OwnerActivity.class.getDeclaredMethod("calendar", JSONObject.class);
            agenda.setAccessible(true);
            JSONObject home = new JSONObject().put("id", "calendar.home").put("name", "Home")
                    .put("writable", false).put("readable", true);
            JSONObject view = new JSONObject().put("day", "2027-04-01").put("events", new JSONArray())
                    .put("sources", new JSONArray().put(home));
            agenda.invoke(owner, view);
            assertNull(find(page, "+  Add event"));
            home.put("writable", true);
            agenda.invoke(owner, view);
            find(page, "+  Add event").performClick();
            find(page, "Home · Household").performClick();
            assertNotNull(find(page, "Choose start time"));
            assertNull(find(page, "Save event"));
            find(page, "Lock").performClick();
            assertNull(find(page, "Choose start time"));
        }
    }

    private static boolean described(View view, String description) {
        if (description.equals(view.getContentDescription())) return true;
        if (view instanceof ViewGroup parent) {
            for (int i = 0; i < parent.getChildCount(); i++)
                if (described(parent.getChildAt(i), description)) return true;
        }
        return false;
    }

    @Test public void connectedAccountsShowTicksAndHidePersonalDetails() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            android.widget.LinearLayout box = new android.widget.LinearLayout(owner);
            Method render = OwnerActivity.class.getDeclaredMethod("renderAccounts",
                    android.widget.LinearLayout.class, JSONArray.class);
            render.setAccessible(true);
            JSONArray values = new JSONArray();
            for (String id : new String[]{"google", "microsoft"}) {
                values.put(new JSONObject().put("provider_id", id).put("connected", true)
                        .put("healthy", true).put("can_reconnect", true)
                        .put("state", id.equals("google") ? "Partial permissions" : "Connected")
                        .put("account", new JSONObject().put("account_email", "unit@example.test"))
                        .put("granted_capabilities", new JSONArray().put("private capability")));
            }
            render.invoke(owner, box, values);
            assertTrue(described(box, "Google connected"));
            assertTrue(described(box, "Outlook Mail connected"));
            assertNull(find(box, "unit@example.test"));
            assertNull(find(box, "private capability"));
            assertNull(find(box, "Reconnect Google"));
            box.removeAllViews();
            values.getJSONObject(0).put("state", "Reconnect required");
            values.getJSONObject(1).put("healthy", false).put("state", "Provider unavailable");
            render.invoke(owner, box, values);
            assertFalse(described(box, "Google connected"));
            assertFalse(described(box, "Outlook Mail connected"));
            assertNotNull(find(box, "Reconnect Google"));
            assertNull(find(box, "Reconnect Outlook Mail"));
            assertNotNull(find(box, "Unavailable"));
        }
    }

    @Test public void calendarConsentIsIndependentAndOutagesNeverPromptForAccess() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            android.widget.LinearLayout box = new android.widget.LinearLayout(owner);
            Method render = OwnerActivity.class.getDeclaredMethod("calendarAccount",
                    android.widget.LinearLayout.class, JSONObject.class);
            render.setAccessible(true);
            JSONObject status = new JSONObject().put("linked", true).put("readable", true);
            render.invoke(owner, box, status);
            assertTrue(described(box, "Outlook Calendar connected"));
            assertNull(find(box, "Link Outlook calendar"));
            box.removeAllViews();
            render.invoke(owner, box, status.put("readable", false));
            assertFalse(described(box, "Outlook Calendar connected"));
            assertNull(find(box, "Link Outlook calendar"));
            box.removeAllViews();
            render.invoke(owner, box, new JSONObject());
            assertNotNull(find(box, "Unavailable"));
            assertNull(find(box, "Link Outlook calendar"));
            box.removeAllViews();
            render.invoke(owner, box, status.put("linked", false));
            assertNotNull(find(box, "Link Outlook calendar"));
        }
    }

    @Test public void compactUnlockAndNavigationKeepTheirTouchTargets() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            Field shell = OwnerActivity.class.getDeclaredField("shell");
            shell.setAccessible(true);
            View root = (View) shell.get(owner);
            float scale = owner.getResources().getDisplayMetrics().density;
            int width = Math.round(320 * scale);
            int height = Math.round(640 * scale);
            for (boolean locked : new boolean[]{true, false}) {
                if (!locked) showFixture(owner);
                root.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                        View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY));
                root.layout(0, 0, width, height);
                if (locked) {
                    View unlock = find(root, "Unlock Jarvis");
                    assertTrue(unlock.getHeight() >= 48 * scale);
                    assertNull(find(root, "Shopping"));
                } else {
                    int last = -1;
                    for (String item : new String[]{"Approvals", "Shopping", "Calendar", "Accounts"}) {
                        View tab = find(root, item);
                        assertTrue(tab.getHeight() >= 48 * scale);
                        assertTrue(tab.getWidth() >= 48 * scale);
                        assertTrue(tab.getLeft() >= last);
                        last = tab.getRight();
                    }
                    assertTrue(last <= width);
                    assertTrue(described(root, "Settings"));
                }
            }
        }
    }

    @Test public void sharedBasketDoesNotUnlockOrLaunchCheckout() throws Exception {
        Intent intent = new Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_TEXT, "Milk £1.50\nDelivery £3.00\nTotal £4.50");
        try (var screen = Robolectric.buildActivity(OwnerActivity.class, intent).setup()) {
            OwnerActivity owner = screen.get();
            View page = owner.getWindow().getDecorView();
            assertNotNull(find(page, "Unlock Jarvis"));
            assertNull(find(page, "£4.50"));
            assertFalse(owner.getIntent().hasExtra(Intent.EXTRA_TEXT));
            showFixture(owner);
            find(page, "Shopping").performClick();
            assertNotNull(find(page, "Basket review"));
            assertNotNull(find(page, "£4.50"));
            assertNull(find(page, "Save event"));
            assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            find(page, "Lock").performClick();
            assertNull(find(page, "£4.50"));
            showFixture(owner);
            find(page, "Shopping").performClick();
            assertNull(find(page, "£4.50"));
            assertNotNull(find(page, "Import basket"));
        }
    }
}
