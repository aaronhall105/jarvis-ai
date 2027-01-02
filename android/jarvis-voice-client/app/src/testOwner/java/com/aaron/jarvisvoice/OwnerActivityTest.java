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
            assertNotNull(find(page, "Shop manually"));
            assertNull(find(page, "Order shopping"));
            assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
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

    @Test public void manualShopOpensSelectedShopOnlyAfterFreshRead() throws Exception {
        for (boolean same : new boolean[]{true, false}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                JSONArray items = new JSONArray().put("Milk");
                String body = new JSONObject().put("shared",same ? items : new JSONArray().put("Tea"))
                        .put("tesco",JSONObject.NULL).toString();
                var requests = new java.util.concurrent.ConcurrentLinkedQueue<okhttp3.Request>();
                var transport = new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                    requests.add(chain.request());
                    return new okhttp3.Response.Builder().request(chain.request()).protocol(okhttp3.Protocol.HTTP_1_1)
                            .code(200).message("OK").body(okhttp3.ResponseBody.create(body,
                                    okhttp3.MediaType.get("application/json"))).build();
                }).build();
                Field core = OwnerActivity.class.getDeclaredField("core");
                core.setAccessible(true);
                core.set(owner,new OwnerCore("https://core.example","fixture",transport));
                Method shop = OwnerActivity.class.getDeclaredMethod("retailer",JSONArray.class,boolean.class);
                shop.setAccessible(true);
                shop.invoke(owner,items,true);
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
                find(page, "Open Tesco manually").performClick();
                Field worker = OwnerActivity.class.getDeclaredField("worker");
                worker.setAccessible(true);
                ((java.util.concurrent.ExecutorService) worker.get(owner)).submit(() -> {})
                        .get(5, java.util.concurrent.TimeUnit.SECONDS);
                Shadows.shadowOf(Looper.getMainLooper()).idle();
                assertEquals(1, requests.size());
                assertEquals("GET",requests.element().method());
                assertEquals("/api/integrations/mobile/shopping",requests.element().url().encodedPath());
                Intent next = Shadows.shadowOf(owner).getNextStartedActivity();
                if (same) {
                    assertNotNull(next);
                    assertEquals(Intent.ACTION_VIEW,next.getAction());
                    assertEquals("https://www.tesco.com/shop/en-GB",next.getDataString());
                    assertNull(next.getExtras());
                    assertNotNull(find(page, "Unlock Jarvis"));
                } else {
                    assertNull(next);
                    assertNotNull(find(page, "Refresh shopping"));
                }
            }
        }
    }

    @Test public void expiredAndWaitingProposalsCannotOpenFromApproval() throws Exception {
        var items = new JSONArray().put("Milk");
        var proposal = new JSONObject().put("items",items).put("state","waiting");
        var view = new JSONObject().put("shared",items).put("tesco",proposal);
        assertFalse(OwnerActivity.matchesReview(view,items,true));
        proposal.put("state","approved");
        assertTrue(OwnerActivity.matchesReview(view,items,true));
        assertFalse(OwnerActivity.matchesReview(view,new JSONArray().put("Tea"),true));
        view.put("tesco",JSONObject.NULL);
        assertFalse(OwnerActivity.matchesReview(view,items,true));
        assertFalse(OwnerActivity.matchesReview(new JSONObject(),items,false));
        assertFalse(OwnerActivity.matchesReview(view,new JSONArray(),false));
    }

    @Test public void importedTextCannotChooseCheckoutAddress() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            showFixture(owner);
            View page = owner.getWindow().getDecorView();
            Method review = OwnerActivity.class.getDeclaredMethod("basketReview",BasketReview.class);
            review.setAccessible(true);
            review.invoke(owner,BasketReview.read("https://example.test/\nTotal £5.30"));
            assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            find(page, "Open Tesco basket").performClick();
            Intent next = Shadows.shadowOf(owner).getNextStartedActivity();
            assertEquals("https://www.tesco.com/groceries/en-GB/trolley",next.getDataString());
            assertNull(next.getExtras());
            assertNotNull(find(page, "Unlock Jarvis"));
            assertEquals("https://www.amazon.co.uk/gp/cart/view.html",OwnerActivity.shopPage(false,true).toString());
            assertEquals("https://www.amazon.co.uk/",OwnerActivity.shopPage(false,false).toString());
        }
    }
    @Test public void orderShoppingStartsOneJobAndNeverLaunchesCheckout() throws Exception {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                JSONArray items = new JSONArray().put("Tea");
                JSONObject job = new JSONObject().put("state","idle").put("ticket","a".repeat(48));
                JSONObject snapshot = new JSONObject().put("shared",items).put("ids",new JSONArray().put("id"))
                        .put("tesco",JSONObject.NULL).put("basket",job);
                String body = new JSONObject().put("state","working").toString();
                var requests = new java.util.concurrent.ConcurrentLinkedQueue<okhttp3.Request>();
                var transport = new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                    requests.add(chain.request());
                    return new okhttp3.Response.Builder().request(chain.request()).protocol(okhttp3.Protocol.HTTP_1_1)
                            .code(202).message("OK").body(okhttp3.ResponseBody.create(body,
                                    okhttp3.MediaType.get("application/json"))).build();
                }).build();
                Field core = OwnerActivity.class.getDeclaredField("core");
                core.setAccessible(true);
                core.set(owner,new OwnerCore("https://core.example","fixture",transport));
                Method shop = OwnerActivity.class.getDeclaredMethod("shopping",JSONObject.class);
                shop.setAccessible(true);
                shop.invoke(owner,snapshot);
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
                assertNotNull(find(page, "Order shopping"));
                find(page, "Order shopping").performClick();
                Field worker = OwnerActivity.class.getDeclaredField("worker");
                worker.setAccessible(true);
                ((java.util.concurrent.ExecutorService) worker.get(owner)).submit(() -> {})
                        .get(5, java.util.concurrent.TimeUnit.SECONDS);
                Shadows.shadowOf(Looper.getMainLooper()).idle();
                assertEquals(1, requests.size());
                assertEquals("POST",requests.element().method());
                assertEquals("/api/integrations/mobile/shopping/tesco",requests.element().url().encodedPath());
                assertNotNull(find(page,"Check progress"));
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            }
    }

    @Test public void ownerBasketChecksFreshResultBeforeOpeningOnlyTheBasket() throws Exception {
        for (String status : new String[]{"ready","changed","working","unknown","restricted","signin","unlinked","review","partial"}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                JSONArray items = new JSONArray().put("Tea");
                JSONObject job = new JSONObject().put("state","ready").put("subtotal",180)
                    .put("products",new JSONArray().put(new JSONObject().put("name","Tea").put("pence",180)))
                    .put("url","https://example.test/untrusted");
                JSONObject snapshot = new JSONObject().put("shared",items).put("tesco",JSONObject.NULL)
                        .put("basket",job);
                String body = new JSONObject(snapshot.toString().replace("\"ready\"","\""+status+"\"")).toString();
                var requests = new java.util.concurrent.ConcurrentLinkedQueue<okhttp3.Request>();
                var transport = new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                    requests.add(chain.request());
                    return new okhttp3.Response.Builder().request(chain.request()).protocol(okhttp3.Protocol.HTTP_1_1)
                            .code(200).message("OK").body(okhttp3.ResponseBody.create(body,
                                    okhttp3.MediaType.get("application/json"))).build();
                }).build();
                Field core = OwnerActivity.class.getDeclaredField("core");
                core.setAccessible(true);
                core.set(owner,new OwnerCore("https://core.example","fixture",transport));
                Method shop = OwnerActivity.class.getDeclaredMethod("shopping",JSONObject.class);
                shop.setAccessible(true);
                shop.invoke(owner,snapshot);
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
                assertNotNull(find(page, "Approve & open basket"));
                find(page, "Approve & open basket").performClick();
                Field worker = OwnerActivity.class.getDeclaredField("worker");
                worker.setAccessible(true);
                ((java.util.concurrent.ExecutorService) worker.get(owner)).submit(() -> {})
                        .get(5, java.util.concurrent.TimeUnit.SECONDS);
                Shadows.shadowOf(Looper.getMainLooper()).idle();
                assertEquals(1, requests.size());
                assertEquals("GET",requests.element().method());
                Intent next = Shadows.shadowOf(owner).getNextStartedActivity();
                if (status.equals("ready")) {
                    assertNotNull(next);
                    assertEquals("https://www.tesco.com/groceries/en-GB/trolley",next.getDataString());
                    assertNull(next.getExtras());
                    assertNotNull(find(page, "Unlock Jarvis"));
                } else assertNull(next);
            }
        }
    }

    @Test public void onlyAnUnlockedOriginatingActivityCanReturnBrowserControl() throws Exception {
        for (String state : new String[]{"idle","owner","checking","restricted","unavailable"}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                Method panel = OwnerActivity.class.getDeclaredMethod("signInPanel",String.class);
                panel.setAccessible(true);
                panel.invoke(owner,state);
                assertEquals(state.equals("idle"), find(page,"Sign in at Tesco") != null);
                assertNull(find(page,"Hand back to Jarvis"));
                if (state.equals("owner")) {
                    Field claim = OwnerActivity.class.getDeclaredField("handBack");
                    claim.setAccessible(true);
                    claim.set(owner,"b".repeat(48));
                    panel.invoke(owner,state);
                    assertNotNull(find(page,"Hand back to Jarvis"));
                    assertNotNull(find(page,"Cancel sign-in"));
                    find(page,"Lock").performClick();
                    assertNull(find(page,"Hand back to Jarvis"));
                }
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            }
        }
    }
    @Test public void signedOutOrderShowsAnOwnerPromptWithoutLaunchingTheShop() throws Exception {
        try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
            OwnerActivity owner = screen.get();
            showFixture(owner);
            View page = owner.getWindow().getDecorView();
            find(page,"Shopping").performClick();
            var requests = new java.util.concurrent.ConcurrentLinkedQueue<String>();
            var transport = new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                var req=chain.request();
                assertEquals("/api/integrations/mobile/shopping/tesco/session",req.url().encodedPath());
                okio.Buffer b=new okio.Buffer();
                req.body().writeTo(b);
                String action=b.readUtf8();
                requests.add(action);
                String body=action.contains("start")
                        ? "{\"state\":\"starting\",\"proof\":\"" + "a".repeat(48) + "\",\"screen\":\"" + "b".repeat(48) + "\"}"
                        : "{\"state\":\"owner\"}";
                return new okhttp3.Response.Builder().request(req).protocol(okhttp3.Protocol.HTTP_1_1)
                        .code(200).message("OK").body(okhttp3.ResponseBody.create(body,
                        okhttp3.MediaType.get("application/json"))).build();
            }).build();
            Field core = OwnerActivity.class.getDeclaredField("core");
            core.setAccessible(true);
            core.set(owner,new OwnerCore("https://test.fixture.ts.net:18811","fixture",transport));
            JSONObject result=new JSONObject("{\"browser\":\"idle\",\"basket\":{\"state\":\"unlinked\"},\"shared\":[\"Tea\"],\"ids\":[\"id1\"]}");
            Method shop=OwnerActivity.class.getDeclaredMethod("shopping",JSONObject.class);
            shop.setAccessible(true);
            shop.invoke(owner,result);
            assertNotNull(find(page,"Order shopping"));
            find(page,"Order shopping").performClick();
            Field worker=OwnerActivity.class.getDeclaredField("worker");
            worker.setAccessible(true);
            ((java.util.concurrent.ExecutorService)worker.get(owner)).submit(()->{}).get(5,java.util.concurrent.TimeUnit.SECONDS);
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            assertEquals(java.util.List.of("{\"action\":\"start\"}","{\"action\":\"status\"}"),new java.util.ArrayList<>(requests));
            assertNotNull(find(page,"Continue to Tesco"));
            assertNotNull(find(page,"Cancel sign-in"));
            assertNull(find(page,"Hand back to Jarvis"));
            assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            find(page,"Lock").performClick();
            assertNull(find(page,"Continue to Tesco"));
        }
    }

    @Test public void tabIsScopedToTheScreenAndCannotOpenAnArbitraryApp() throws Exception {
        String link = OwnerCore.viewer("https://test.fixture.ts.net:18811","b".repeat(48));
        for(String browser:new String[]{"com.android.chrome","com.sec.android.app.sbrowser"}) {
            Intent tab = TescoTab.intent(Uri.parse(link),browser);
            assertEquals(browser,tab.getPackage());
            assertTrue(tab.hasExtra("android.support.customtabs.extra.SESSION"));
            assertEquals(link,tab.getDataString());
            assertNull(tab.getData().getQuery());
            assertEquals(2,tab.getExtras().size());
            for (String bad : new String[]{"https://www.tesco.com/", link.replace("https:", "http:"),
                    link+"?password=fixture",link.replace("18931","18811"),link.replace("#","?")}) {
                assertNull(TescoTab.intent(Uri.parse(bad),browser));
            }
        }
        assertNull(TescoTab.intent(Uri.parse(link),"untrusted.example"));
    }

    @Test public void returningOwnerCanPrepareOnceOrCancelWithoutSendingTheList() throws Exception {
        for (String mode : new String[]{"continue","cancel","changed","restricted"}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner=screen.get();
                showFixture(owner);
                View page=owner.getWindow().getDecorView();
                find(page,"Shopping").performClick();
                JSONObject view=new JSONObject("{\"shared\":[\"Tea\"],\"ids\":[\"1\"],\"tesco\":null,\"browser\":\"ready\"}");
                String ticket="a".repeat(48);
                view.put("basket",new JSONObject().put("state","idle").put("ticket",ticket));
                Field pending=OwnerActivity.class.getDeclaredField("pendingList");
                pending.setAccessible(true);
                pending.set(owner,OwnerCore.listKey(view));
                if ("changed".equals(mode)) view.put("ids",new JSONArray().put("2"));
                var calls=new java.util.concurrent.ConcurrentLinkedQueue<String>();
                var transport=new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                    var request=chain.request();
                    String response;
                    if ("GET".equals(request.method())) {
                        calls.add("read");
                        response=view.toString();
                    } else {
                        okio.Buffer out=new okio.Buffer();
                        request.body().writeTo(out);
                        String body=out.readUtf8();
                        assertFalse(body.contains("Tea"));
                        if (request.url().encodedPath().endsWith("/tesco")) {
                            assertEquals("{\"ticket\":\""+ticket+"\"}",body);
                            calls.add("basket");
                            response="{\"state\":\"working\"}";
                        } else if(body.contains("release")) {
                            calls.add("release");
                            response="{\"state\":\"checking\"}";
                        } else if(body.contains("cancel")) {
                            calls.add("cancel");
                            response="{\"state\":\"stopped\"}";
                        } else {
                            calls.add("status");
                            response=mode.equals("restricted")?"{\"state\":\"restricted\"}":"{\"state\":\"ready\"}";
                        }
                    }
                    return new okhttp3.Response.Builder().request(request).protocol(okhttp3.Protocol.HTTP_1_1)
                            .code(200).message("OK").body(okhttp3.ResponseBody.create(response,
                                    okhttp3.MediaType.get("application/json"))).build();
                }).build();
                Field core=OwnerActivity.class.getDeclaredField("core");
                core.setAccessible(true);
                core.set(owner,new OwnerCore("https://test.fixture.ts.net:18811","fixture",transport));
                Field proof=OwnerActivity.class.getDeclaredField("handBack");
                proof.setAccessible(true);
                proof.set(owner,"c".repeat(48));
                Method panel=OwnerActivity.class.getDeclaredMethod("signInPanel",String.class);
                panel.setAccessible(true);
                panel.invoke(owner,"owner");
                assertTrue(calls.isEmpty());
                find(page,mode.equals("cancel")?"Cancel sign-in":"Hand back & prepare basket").performClick();
                Field worker=OwnerActivity.class.getDeclaredField("worker");
                worker.setAccessible(true);
                for (int i=0;i<4;i++) {
                    ((java.util.concurrent.ExecutorService)worker.get(owner)).submit(()->{}).get(5,java.util.concurrent.TimeUnit.SECONDS);
                    Shadows.shadowOf(Looper.getMainLooper()).idle();
                }
                assertNull(proof.get(owner));
                assertNull(pending.get(owner));
                assertEquals(switch (mode) {
                    case "cancel" -> "cancel,read";
                    case "restricted" -> "release,status";
                    case "changed" -> "release,status,read";
                    default -> "release,status,read,basket";
                },String.join(",",calls));
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            }
        }
    }
    @Test public void aStoppedBrowserOverridesAnOldTicketAndNeverLaunchesTheShop() throws Exception {
        for (String state : new String[]{"restricted","unavailable","stopped","starting","checking","owner"}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                JSONObject snapshot = new JSONObject().put("browser",state)
                        .put("shared",new JSONArray().put("Tea")).put("ids",new JSONArray().put("id"))
                        .put("basket",new JSONObject().put("state","idle").put("ticket","a".repeat(48)));
                Method shop = OwnerActivity.class.getDeclaredMethod("shopping",JSONObject.class);
                shop.setAccessible(true);
                shop.invoke(owner,snapshot);
                assertNull(state,find(page,"Order shopping"));
                assertNull(find(page,"Sign in at Tesco"));
                assertNotNull(find(page,"Shop manually"));
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
            }
        }
    }
    @Test public void foodReviewRequiresConsentAndChecksCurrentItemsBeforeSharing() throws Exception {
        for (String mode : new String[]{"copy","stale","transfer","badLink","locked","expired"}) {
            try (var screen = Robolectric.buildActivity(OwnerActivity.class).setup()) {
                OwnerActivity owner = screen.get();
                showFixture(owner);
                View page = owner.getWindow().getDecorView();
                find(page, "Shopping").performClick();
                var clipboard = owner.getSystemService(android.content.ClipboardManager.class);
                clipboard.clearPrimaryClip();
                var calls = new java.util.concurrent.ConcurrentLinkedQueue<String>();
                String ticket = "f".repeat(48);
                String link = "https://graph.whisk.com/v1/lists/transfers/" + "a".repeat(32) + "/landing";
                boolean partner = java.util.Set.of("transfer","badLink","expired").contains(mode);
                JSONObject snapshot = new JSONObject().put("browser","restricted")
                        .put("shared",new JSONArray().put("2 l milk").put("Tea & coffee"))
                        .put("ids",new JSONArray().put("1").put("2")).put("tesco",JSONObject.NULL);
                if (partner) snapshot.put("foodTicket",ticket);
                var transport = new okhttp3.OkHttpClient.Builder().addInterceptor(chain -> {
                    var req = chain.request();
                    calls.add(req.method()+" "+req.url().encodedPath());
                    String body;
                    if (req.method().equals("POST")) {
                        okio.Buffer b = new okio.Buffer();
                        req.body().writeTo(b);
                        assertEquals("{\"ticket\":\"" + ticket + "\"}",b.readUtf8());
                        assertTrue(req.body().isOneShot());
                        body = "{\"landingUrl\":\"" + link + (mode.equals("badLink") ? "?bad" : "") + "\"}";
                    } else {
                        body = snapshot.toString().replace("\"2\"",mode.equals("stale") ? "\"3\"" : "\"2\"");
                    }
                    return new okhttp3.Response.Builder().request(req).protocol(okhttp3.Protocol.HTTP_1_1)
                            .code(mode.equals("expired") ? 409 : 200).message("OK")
                            .body(okhttp3.ResponseBody.create(body,okhttp3.MediaType.get("application/json"))).build();
                }).build();
                Field core = OwnerActivity.class.getDeclaredField("core");
                core.setAccessible(true);
                core.set(owner,new OwnerCore("https://test.fixture.ts.net:18811","fixture",transport));
                Method shop = OwnerActivity.class.getDeclaredMethod("shopping",JSONObject.class);
                shop.setAccessible(true);
                shop.invoke(owner,snapshot);
                find(page,"Shop with Samsung Food").performClick();
                assertTrue(calls.isEmpty());
                assertFalse(clipboard.hasPrimaryClip());
                assertNull(Shadows.shadowOf(owner).getNextStartedActivity());
                assertNotNull(find(page,"•  Tea & coffee"));
                View approve = find(page, partner ? "Send list for matching" : "Copy list and open Samsung Food");
                assertNotNull(approve);
                approve.performClick();
                if (mode.equals("locked")) find(page,"Lock").performClick();
                Field worker = OwnerActivity.class.getDeclaredField("worker");
                worker.setAccessible(true);
                ((java.util.concurrent.ExecutorService)worker.get(owner)).submit(()->{}).get(5,java.util.concurrent.TimeUnit.SECONDS);
                Shadows.shadowOf(Looper.getMainLooper()).idle();
                var intent = Shadows.shadowOf(owner).getNextStartedActivity();
                if (mode.equals("locked")) {
                    assertFalse(clipboard.hasPrimaryClip());
                    assertNull(intent);
                    continue;
                }
                assertEquals(java.util.List.of(partner ? "POST /api/integrations/mobile/shopping/food"
                        : "GET /api/integrations/mobile/shopping"),new java.util.ArrayList<>(calls));
                if (mode.equals("copy")) {
                    var clip = clipboard.getPrimaryClip();
                    assertEquals("2 l milk\nTea & coffee",clip.getItemAt(0).getText().toString());
                    assertTrue(clip.getDescription().getExtras().getBoolean("android.content.extra.IS_SENSITIVE"));
                    assertEquals("https://app.samsungfood.com/",intent.getDataString());
                } else {
                    assertFalse(clipboard.hasPrimaryClip());
                    if (mode.equals("transfer")) assertEquals(link,intent.getDataString());
                    else assertNull(intent);
                }
            }
        }
    }
}
