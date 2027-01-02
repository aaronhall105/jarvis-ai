package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Protocol;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.Buffer;

import static org.junit.Assert.*;

public class OwnerCoreTest {
    private final List<Request> requests = new ArrayList<>();
    private static final String BASE = "https://core.example";
    private static final String ID = "interaction:one";

    private static JSONObject pending() throws Exception {
        return new JSONObject().put("task_id", ID).put("status", "WAITING_FOR_YOU")
                .put("title", "Check reminder").put("summary", "Schedule for tomorrow?")
                .put("conversation_id", "test").put("requires_user_action", true)
                .put("can_confirm", true).put("can_decline", true)
                .put("metadata", new JSONObject().put("interaction_id", "one"));
    }

    private OwnerCore fake(String get, String post) {
        OkHttpClient transport = new OkHttpClient.Builder().addInterceptor(chain -> {
            Request req = chain.request();
            requests.add(req);
            assertEquals("core.example", req.url().host());
            assertEquals("Bearer fixture", req.header("Authorization"));
            String body = req.method().equals("GET") ? get : post;
            if (body == null) throw new IOException();
            return new Response.Builder().code(200).protocol(Protocol.HTTP_1_1)
                    .message("OK").request(req)
                    .body(ResponseBody.create(body, MediaType.get("application/json"))).build();
        }).build();
        return new OwnerCore(BASE, "fixture", transport);
    }

    @Test public void rejectsUnsafeAddressesAndHeaderValues() {
        for (String input : new String[]{"http://core.example", "https://any@core.example",
                BASE + "/path", BASE + "/../", BASE + "#a", BASE + "?a", BASE + "\\x"}) {
            assertThrows(IllegalArgumentException.class, () -> OwnerCore.origin(input));
        }
        assertEquals(8443, OwnerCore.origin(BASE + ":8443/").port());
        assertThrows(IllegalArgumentException.class, () -> new OwnerCore(BASE, "a\nb"));
    }

    @Test public void listOnlyWaiting() throws Exception {
        assertEquals(0, fake("{\"tasks\":[]}", null).tasks().length());
        assertEquals("WAITING_FOR_YOU", requests.get(0).url().queryParameter("filter"));
        assertEquals("GET", requests.get(0).method());
    }

    @Test public void neverDispatchesArbitraryIds() {
        assertThrows(IllegalArgumentException.class, () -> fake("", "").task("interaction:a/confirm"));
        assertTrue(requests.isEmpty());
    }

    @Test public void explicitFlagsRequired() throws Exception {
        assertTrue(OwnerCore.eligible(pending(), true));
        assertFalse(OwnerCore.eligible(pending().put("can_confirm", "true"), true));
        assertFalse(OwnerCore.eligible(pending().put("can_decline", false), false));
        assertFalse(OwnerCore.eligible(pending().put("status", "COMPLETED"), true));
        assertFalse(OwnerCore.eligible(pending().put("requires_user_action", false), true));
        assertFalse(OwnerCore.eligible(pending().put("task_id", "interaction:two"), true));
        assertFalse(OwnerCore.eligible(pending().put("summary", ""), true));
    }

    @Test public void excludesSensitiveOtherRoutes() throws Exception {
        for (String source : List.of("email_bulk", "email_group", "important_only", "tesco", "developer")) {
            JSONObject task = pending().put("task_id", source + ":one");
            assertFalse(OwnerCore.eligible(task, true));
            assertFalse(OwnerCore.eligible(task, false));
        }
    }

    @Test public void oneIdentifiablePlanStepRequired() throws Exception {
        JSONArray ids = new JSONArray().put("step");
        JSONObject t = pending().put("task_id", "agent_plan:p").put("metadata",
                new JSONObject().put("plan_id", "p").put("confirmation_step_ids", ids));
        assertFalse(OwnerCore.eligible(t, true));
        t.put("planned_steps", new JSONArray().put(new JSONObject().put("step_id", "step").put("title", "Review").put("status", "awaiting_approval")));
        t.put("summary", JSONObject.NULL);
        assertTrue(OwnerCore.eligible(t, true));
        assertEquals("Review", OwnerCore.step(t));
        t.getJSONObject("metadata").put("plan_id", "changed");
        assertFalse(OwnerCore.eligible(t, true));
        t.getJSONObject("metadata").put("plan_id", "p");
        ids.put("other");
        assertFalse(OwnerCore.eligible(t, true));
    }

    @Test public void staleAndAmbiguousStepsAreNeverEligible() throws Exception {
        JSONObject step = new JSONObject().put("step_id", "one").put("status", "succeeded").put("title", "Example");
        JSONArray steps = new JSONArray().put(step);
        JSONObject task = pending().put("task_id", "executive:job").put("planned_steps", steps)
                .put("metadata", new JSONObject().put("plan_id", "p")
                        .put("confirmation_step_ids", new JSONArray().put("one")));
        assertFalse(OwnerCore.eligible(task, true));
        step.put("status", "awaiting_approval");
        assertTrue(OwnerCore.eligible(task, true));
        steps.put(new JSONObject(step.toString()).put("step_id", "two"));
        assertFalse(OwnerCore.eligible(task, true));
    }

    @Test public void confirmsOnlyOnceAfterRecheck() throws Exception {
        String reply = pending().put("status", "RUNNING").toString();
        assertEquals("running", fake(pending().toString(), reply).decide(pending(), true, () -> true));
        assertEquals(2, requests.size());
        assertEquals("GET", requests.get(0).method());
        assertEquals("/api/tasks/interaction:one/confirm", requests.get(1).url().encodedPath());
        assertTrue(requests.get(1).body().isOneShot());
    }

    @Test public void declineIsSeparateAndCarriesRequestId() throws Exception {
        String reply = pending().put("status", "CANCELLED").toString();
        assertEquals("cancelled", fake(pending().toString(), reply).decide(pending(), false, () -> true));
        assertEquals("/api/tasks/interaction:one/decline", requests.get(1).url().encodedPath());
        assertFalse(body().getString("request_id").isBlank());
    }

    private JSONObject body() throws Exception {
        Buffer buffer = new Buffer();
        requests.get(requests.size() - 1).body().writeTo(buffer);
        return new JSONObject(buffer.readUtf8());
    }

    @Test public void changedOrLockedSendsNoDecision() throws Exception {
        OwnerCore changed = fake(pending().put("summary", "Different").toString(), null);
        assertThrows(OwnerCore.Changed.class, () -> changed.decide(pending(), true, () -> true));
        OwnerCore same = fake(pending().toString(), null);
        assertThrows(OwnerCore.Changed.class, () -> same.decide(pending(), false, () -> false));
        assertEquals(2, requests.size());
        for (Request r : requests) assertEquals("GET", r.method());
    }

    @Test public void unknownResultIsNotResent() throws Exception {
        OwnerCore core = fake(pending().toString(), null);
        assertThrows(IOException.class, () -> core.decide(pending(), true, () -> true));
        assertEquals(2, requests.size());
    }

    @Test public void accountStatusDoesNotForceRefresh() throws Exception {
        assertEquals(0, fake("{\"providers\":[]}", null).providers().length());
        assertEquals("false", requests.get(0).url().queryParameter("refresh"));
    }

    @Test public void googleReadScopesOnly() throws Exception {
        String url = "https://accounts.google.com/o/oauth2/v2/auth?response_type=code&client_id=test&state=test&code_challenge=test&code_challenge_method=S256";
        OwnerCore core = fake("", new JSONObject().put("authorization_url", url).toString());
        assertEquals(url, core.start("google"));
        JSONArray scopes = body().getJSONArray("features");
        assertEquals(3, scopes.length());
        for (int i = 0; i < scopes.length(); i++) assertTrue(scopes.getString(i).endsWith("_read"));
    }

    @Test public void microsoftRequiresApprovedDestination() throws Exception {
        String url = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?response_type=code&client_id=test&state=test&code_challenge=test&code_challenge_method=S256";
        assertEquals(url, fake("", new JSONObject().put("authorization_url", url).toString()).start("microsoft"));
        assertTrue(body().getBoolean("connect"));
        OwnerCore bad = fake("", new JSONObject().put("authorization_url", url.replace(".com/", ".com.example/")).toString());
        assertThrows(IOException.class, () -> bad.start("microsoft"));
        assertThrows(IllegalArgumentException.class, () -> bad.start("other"));
    }

    @Test public void shoppingIsReadOnlyAndIncompleteResponsesAreRejected() throws Exception {
        assertEquals(0, fake("{\"shared\":[],\"tesco\":null}",null).shopping().getJSONArray("shared").length());
        assertEquals("GET",requests.get(0).method());
        assertEquals("/api/integrations/mobile/shopping",requests.get(0).url().encodedPath());
        assertThrows(IOException.class, () -> fake("{}", null).shopping());
    }

    @Test public void dailyEditsAreOneShot() throws Exception {
        String day = "2027-04-01";
        OwnerCore c = fake(new JSONObject().put("day",day).toString(),new JSONObject()
                .put("events",new JSONArray()).put("shared",new JSONArray()).put("ids",new JSONArray()).toString());
        c.changeList("rename","a","Tea","Milk");
        c.agenda(java.time.LocalDate.parse(day));
        c.createEvent(new JSONObject().put("destination","outlook"));
        assertEquals(3,requests.size());
        assertTrue(requests.get(0).body().isOneShot());
        Buffer buffer = new Buffer();
        requests.get(0).body().writeTo(buffer);
        assertEquals("Tea",new JSONObject(buffer.readUtf8()).getString("previous"));
        assertEquals(day,requests.get(1).url().queryParameter("day"));
        assertTrue(requests.get(2).body().isOneShot());
        assertEquals("/api/integrations/mobile/calendar",requests.get(2).url().encodedPath());
        assertThrows(IOException.class, () -> fake(null,null).changeList("add","","","Tea"));
        assertEquals(4,requests.size());
    }

    @Test public void monthIsOneReadForSelectedDay() throws Exception {
        String day = "2027-03-08";
        fake(new JSONObject().put("day",day).toString(),null).month(java.time.LocalDate.parse(day));
        assertEquals(1, requests.size());
        assertEquals("GET",requests.get(0).method());
        assertEquals(day,requests.get(0).url().queryParameter("day"));
        assertEquals("true",requests.get(0).url().queryParameter("month"));
    }

    @Test public void unknownCalendarStatusCannotMasqueradeAsUnlinked() throws Exception {
        assertEquals(0, fake(null, null).calendarStatus().length());
        assertEquals(0, fake("{}", null).calendarStatus().length());
        JSONObject source = new JSONObject().put("id", "outlook")
                .put("linked", true).put("readable", true);
        String data = new JSONObject().put("day", java.time.LocalDate.now(
                java.time.ZoneId.of("Europe/London")).toString())
                .put("events", new JSONArray().put("fixture"))
                .put("sources", new JSONArray().put(source)).toString();
        JSONObject status = fake(data, null).calendarStatus();
        assertTrue(status.getBoolean("readable"));
        assertFalse(status.has("events"));
    }

    @Test public void prepareOnlySendsTheSingleUseTicket() throws Exception {
        OwnerCore client = fake(null,"{\"state\":\"working\"}");
        String ticket = "a".repeat(48);
        assertThrows(IOException.class, () -> client.prepareBasket("not trusted"));
        assertEquals(0,requests.size());
        assertEquals("working",client.prepareBasket(ticket).getString("state"));
        assertEquals(1,requests.size());
        Request request = requests.get(0);
        assertEquals("POST",request.method());
        assertEquals(BASE + "/api/integrations/mobile/shopping/tesco",request.url().toString());
        assertTrue(request.body().isOneShot());
        Buffer buffer = new Buffer();
        request.body().writeTo(buffer);
        assertEquals("{\"ticket\":\""+ticket+"\"}",buffer.readUtf8());
    }

    @Test public void viewerIsOnlyOnThePairedPrivateOrigin() throws Exception {
        String screen = "a".repeat(48);
        String origin = "https://test.fixture.ts.net:18811";
        assertEquals("https://test.fixture.ts.net:18931/vnc.html#autoconnect=true&resize=scale&path=screen/"+screen,
                OwnerCore.viewer(origin, screen));
        for (String bad : new String[]{"https://evil.example", origin+"/login", origin+"@evil.example",
                "https://127.0.0.1:18811", "http://test.fixture.ts.net:18811"}) {
            assertThrows(IOException.class, () -> OwnerCore.viewer(bad,screen));
        }
        assertThrows(IOException.class, () -> OwnerCore.viewer(origin,screen+"&redirect=example"));
        assertThrows(IOException.class, () -> fake(null,null).browser("enter_password",""));
        assertThrows(IOException.class, () -> fake(null,null).browser("release",""));
        assertTrue(requests.isEmpty());
    }

    @Test public void onlyControlRequestsTravelThroughCore() throws Exception {
        String screen = "c".repeat(48);
        String proof = "a".repeat(48);
        var transport = new OkHttpClient.Builder().addInterceptor(chain -> {
            Request request = chain.request();
            assertTrue(request.body().isOneShot());
            assertEquals("POST", request.method());
            assertEquals("/api/integrations/mobile/shopping/tesco/session",request.url().encodedPath());
            Buffer buf = new Buffer();
            request.body().writeTo(buf);
            try {
            JSONObject sent = new JSONObject(buf.readUtf8());
            requests.add(request);
            JSONObject reply = new JSONObject().put("viewer","https://example.invalid/");
            switch(sent.getString("action")) {
                case "start":
                    assertEquals(1,sent.length());
                    reply.put("state","starting").put("proof",proof).put("screen",screen);
                    break;
                case "status":
                    assertEquals(1,sent.length());
                    reply.put("state","owner");
                    break;
                case "release":
                    assertEquals(2,sent.length());
                    assertEquals(proof,sent.getString("proof"));
                    reply.put("state","checking");
                    break;
                default: fail();
            }
            return new Response.Builder().request(request).protocol(Protocol.HTTP_1_1).code(200).message("OK")
                    .body(ResponseBody.create(reply.toString(),MediaType.get("application/json"))).build();
            } catch (org.json.JSONException malformed) { throw new AssertionError(malformed); }
        }).build();
        OwnerCore core=new OwnerCore("https://test.fixture.ts.net:18811","fixture",transport);
        JSONObject opened=core.browser("start","");
        assertTrue(opened.getString("viewer").endsWith("screen/"+screen));
        assertFalse(opened.getString("viewer").contains(proof));
        assertFalse(opened.getString("viewer").contains("example.invalid"));
        assertEquals("checking",core.browser("release",opened.getString("proof")).getString("state"));
        assertEquals(3,requests.size());
    }

    @Test public void handoffMustMatchTheOriginalItemsAndOnlyReadStatus() throws Exception {
        JSONObject snapshot = new JSONObject("{\"ids\":[\"1\"],\"shared\":[\"Tea\"],\"tesco\":null,\"browser\":\"ready\"}");
        String expected = OwnerCore.listKey(snapshot);
        String ticket = "f".repeat(48);
        snapshot.put("basket", new JSONObject().put("state","idle").put("ticket",ticket));
        for (String mode : new String[]{"ready","renamed","replaced","working","restricted","stopped","expired","invalid"}) {
            JSONObject fresh = new JSONObject(snapshot.toString());
            switch (mode) {
                case "renamed" -> fresh.put("shared",new JSONArray().put("Coffee"));
                case "replaced" -> fresh.put("ids",new JSONArray().put("2"));
                case "working" -> fresh.getJSONObject("basket").put("state","working");
                case "expired" -> fresh.put("browser","idle");
                case "invalid" -> fresh.getJSONObject("basket").put("ticket","x");
            }
            boolean stop = mode.equals("restricted") || mode.equals("stopped");
            List<String> steps = new ArrayList<>();
            var transport=new OkHttpClient.Builder().addInterceptor(chain -> {
                Request request=chain.request();
                String reply;
                if (request.method().equals("POST")) {
                    assertTrue(request.url().encodedPath().endsWith("/tesco/session"));
                    Buffer buf = new Buffer();
                    request.body().writeTo(buf);
                    assertEquals("{\"action\":\"status\"}", buf.readUtf8());
                    steps.add("status");
                    reply = "{\"state\":\"" + (stop ? mode : "ready") + "\"}";
                } else {
                    assertEquals("GET",request.method());
                    assertTrue(request.url().encodedPath().endsWith("/mobile/shopping"));
                    steps.add("list");
                    reply=fresh.toString();
                }
                return new Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                        .code(200).message("OK").body(ResponseBody.create(reply,MediaType.get("application/json"))).build();
            }).build();
            OwnerCore core = new OwnerCore("https://test.fixture.ts.net:18811","fixture",transport);
            assertEquals(mode.equals("ready")?ticket:null,core.ticketAfterSignIn(expected));
            assertEquals(stop?List.of("status"):List.of("status","list"),steps);
        }
        assertNull(OwnerCore.listKey(new JSONObject()));
        assertNull(OwnerCore.listKey(snapshot.put("ids",new JSONArray().put("1").put("1"))
                .put("shared",new JSONArray().put("Tea").put("Oats"))));
    }

    @Test public void lockAfterStartKeepsOnlyTheHandOffAndNeverRetries() throws Exception {
        List<String> received = new ArrayList<>();
        String claim = "a".repeat(48);
        String screen = "b".repeat(48);
        var transport=new OkHttpClient.Builder().addInterceptor(chain -> {
            requests.add(chain.request());
            String reply="{\"state\":\"starting\",\"proof\":\"" + claim + "\",\"screen\":\"" + screen + "\"}";
            return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1)
                    .code(200).message("OK").body(ResponseBody.create(reply,MediaType.get("application/json"))).build();
        }).build();
        String origin = "https://test.fixture.ts.net:18811";
        OwnerCore core=new OwnerCore(origin,"fixture",transport);
        assertThrows(IOException.class, () -> core.browser("start","",(link,proof) -> {
            received.add(link);
            received.add(proof);
        },()->false));
        assertEquals(List.of(OwnerCore.viewer(origin,screen),claim),received);
        assertEquals(1,requests.size());
    }
}
