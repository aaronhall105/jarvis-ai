package com.aaron.jarvisvoice;

import static org.junit.Assert.*;
import android.view.View;
import android.widget.Button;
import android.widget.TextView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35, qualifiers = "w320dp-h640dp-mdpi")
public class BoundedImprovementUiTest {
    static JSONObject fixture() throws Exception {
        JSONObject offer;
        try (var stream = BoundedImprovementUiTest.class.getResourceAsStream("/bounded-mobile-improvement-offer.json")) {
            offer = new JSONObject(new String(stream.readAllBytes(), StandardCharsets.UTF_8));
        }
        offer.getJSONObject("request").put("expires_at", System.currentTimeMillis()/1000 + 3600);
        return ImprovementDashboardUiTest.fixture().put("implementation", new JSONObject()
            .put("protocol", "bounded-improvement-v1").put("offers", new JSONArray().put(offer))
            .put("work", new JSONArray().put(new JSONObject().put("grant_id", "example")
                .put("title", "Make results clearer").put("state", "ready_for_release"))));
    }
    private static View render(AutonomyActivity activity, JSONObject state) throws Exception {
        Field field = AutonomyActivity.class.getDeclaredField("state"); field.setAccessible(true); field.set(activity, state);
        Method method = AutonomyActivity.class.getDeclaredMethod("render", String.class); method.setAccessible(true);
        method.invoke(activity, (Object) null);
        View root = activity.findViewById(android.R.id.content);
        RedesignNavigationUiTest.layout(root);
        return root;
    }
    @Test public void oneBoundedDecisionAndAllFourViewsRemainReadableAtLargeText() throws Exception {
        RuntimeEnvironment.setFontScale(2f);
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            View root = render(screen.get(), fixture());
            for (String text : new String[]{"Researching", "Available improvements", "In progress", "Results"}) {
                TextView title = ImprovementFlowUiTest.find(root, text);
                assertTrue(title.isAccessibilityHeading());
                assertTrue(title.getRight() <= 320);
            }
            Button approve = (Button) ImprovementFlowUiTest.find(root, "Approve");
            assertNotNull(approve); assertTrue(approve.getMeasuredHeight() >= 48);
            assertNotNull(ImprovementFlowUiTest.find(root, "App and Watch checks may take up to 5 minutes. The AI time and spending limit stay the same."));
            assertNull(ImprovementFlowUiTest.find(root, "Review start"));
            assertNull(ImprovementFlowUiTest.find(root, "Prepare this plan"));
            assertNotNull(ImprovementFlowUiTest.find(root, "Stop development"));
            assertNotNull(ImprovementFlowUiTest.find(root, "Verified changes ready for release review. Not installed yet."));
        } finally { RuntimeEnvironment.setFontScale(1f); }
    }
    @Test public void noSecureLockCannotSendApproval() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            JSONObject state = fixture();
            View root = render(screen.get(), state);
            ImprovementFlowUiTest.find(root, "Approve").performClick();
            assertNotNull(ImprovementFlowUiTest.find(root, "A secure phone lock is required to confirm an owner approval."));
            assertFalse(new ImprovementApprovalStore(screen.get()).pending(state.getJSONObject("implementation").getJSONArray("offers").getJSONObject(0)));
        }
    }
}
