package com.aaron.jarvisvoice;

import static org.junit.Assert.*;
import android.content.Context;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class BoundedImprovementRequestTest {
    private JSONObject offer() throws Exception {
        try (var stream = getClass().getResourceAsStream("/bounded-improvement-offer.json")) {
            return new JSONObject(new String(stream.readAllBytes(), StandardCharsets.UTF_8));
        }
    }
    @Test public void displayedCostNeverRoundsAPaidApprovalToFree() {
        assertEquals("$0.000001", BoundedImprovementRequest.costLabel(1));
        assertEquals("$0.20", BoundedImprovementRequest.costLabel(200000));
        assertEquals("$1.00", BoundedImprovementRequest.costLabel(1000000));
    }
    @Test public void canonicalContractMatchesPython() throws Exception {
        JSONObject offer = offer();
        assertEquals(offer.getString("expected_canonical"),
            AutonomyControl.canonical(BoundedImprovementRequest.fields(offer, 1000)));
    }
    @Test public void alteredBenefitCannotBeApproved() throws Exception {
        JSONObject offer = offer();
        offer.getJSONObject("detail").put("benefit", "Different promised behavior");
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
    }
    @Test public void authorityAndBudgetCannotBeBroadened() throws Exception {
        for (String field : new String[]{"max_calls", "max_cost_microusd", "deadline_seconds"}) {
            JSONObject offer = offer();
            offer.getJSONObject("request").put(field, 1000001);
            assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
        }
        JSONObject offer = offer();
        offer.getJSONObject("request").put("operations", new JSONArray().put("deploy"));
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
    }
    @Test public void protectedMobilePathsCannotBeAuthorized() throws Exception {
        JSONObject offer = offer();
        JSONObject request = offer.getJSONObject("request");
        request.put("profile", "android-presentation-v1");
        request.put("allowed_paths", new JSONArray().put("android/jarvis-voice-client/app/src/main/java/com/aaron/jarvisvoice/AutonomyControl.java"));
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
        request.put("allowed_paths", new JSONArray().put("android/jarvis-voice-client/app/src/main/res/values/colors.xml"));
        assertNotNull(BoundedImprovementRequest.fields(offer, 1000));
    }
    @Test public void duplicateAndRestartDoNotBlockOtherImprovements() throws Exception {
        Context context = RuntimeEnvironment.getApplication();
        ImprovementApprovalStore store = new ImprovementApprovalStore(context);
        JSONObject first = offer(), second = offer();
        second.put("id", "d".repeat(64));
        store.reserve(first);
        ImprovementApprovalStore reopened = new ImprovementApprovalStore(context);
        assertTrue(reopened.pending(first));
        assertFalse(reopened.pending(second));
        assertThrows(IllegalStateException.class, () -> reopened.reserve(first));
        reopened.reserve(second);
        assertTrue(reopened.pending(second));
    }
    @Test public void mobileVerificationHasSeparateSignedBound() throws Exception {
        JSONObject offer = offer(), request = offer.getJSONObject("request");
        request.put("version", 2).put("profile", "watch-presentation-v1")
            .put("verification_seconds", 300).put("allowed_paths", new JSONArray()
                .put("android/jarvis-voice-client/wear/src/main/res/values/strings.xml"));
        assertEquals(300, BoundedImprovementRequest.fields(offer, 1000).get("verification_seconds"));
        assertEquals(offer.getString("expected_mobile_canonical"), AutonomyControl.canonical(BoundedImprovementRequest.fields(offer, 1000)));
        assertEquals("jarvis-bounded-improvement-grant-v2\n", BoundedImprovementRequest.domain(request));
        request.put("verification_seconds", 301);
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
        request.put("verification_seconds", 300).put("deadline_seconds", 121);
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
        request.put("deadline_seconds", 120).put("version", 1);
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
    }
    @Test public void mobileResultNeedsSeparatePublicationApprovalAndRestrictedPaths() throws Exception {
        JSONObject request = DevelopmentProductTest.integration();
        request.put("allowed_paths", new JSONArray().put("android/jarvis-voice-client/wear/src/main/res/values/strings.xml"));
        assertEquals("create_development_pr", AutonomyControl.integrationFields(request).get("action"));
        request.put("allowed_paths", new JSONArray().put("android/jarvis-voice-client/app/src/main/java/com/aaron/jarvisvoice/AutonomyControl.java"));
        assertThrows(IllegalArgumentException.class, () -> AutonomyControl.integrationFields(request));
    }
    @Test public void expiredOrUnknownSchemaCannotEnableApprove() throws Exception {
        JSONObject offer = offer();
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 2000));
        offer.getJSONObject("request").put("extra_authority", true);
        assertThrows(IllegalArgumentException.class, () -> BoundedImprovementRequest.fields(offer, 1000));
    }
}
