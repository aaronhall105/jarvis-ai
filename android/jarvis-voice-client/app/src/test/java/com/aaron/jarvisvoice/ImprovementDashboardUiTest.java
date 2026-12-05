package com.aaron.jarvisvoice;

import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

/** No network, owner key, signed approval, provider request or installed application. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class ImprovementDashboardUiTest {
    static JSONObject fixture() throws Exception {
        JSONArray items = new JSONArray();
        for (int i = 0; i < 7; i++) items.put(new JSONObject().put("id", "finding-" + i)
            .put("state", i == 0 ? "active" : i == 1 ? "failed" : "proposed")
            .put("approval_available", true) // An unprivileged flag must never authorize work.
            .put("evidence", new JSONObject().put("title", "Improve area " + i)
                .put("benefit", "Make this part of Jarvis more reliable.").put("source_sha", "a".repeat(40))));
        JSONArray coverage = new JSONArray()
            .put(new JSONObject().put("area", "voice").put("label", "Voice").put("state", "reviewing"))
            .put(new JSONObject().put("area", "watch").put("label", "Watch").put("state", "partial"));
        return new JSONObject().put("status", "STOPPED")
            .put("development_status", new JSONObject().put("status", "running"))
            .put("discovery", new JSONObject().put("items", items).put("total", 7).put("coverage", coverage));
    }

    @Test public void activeAndFailedWorkDoNotHideOtherSuggestionsOrResearch() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get(); render(activity, fixture());
            View root = activity.findViewById(android.R.id.content);
            for (String title : new String[]{"Researching", "Available improvements", "In progress", "Results", "Improve area 0", "Improve area 4", "More suggestions"})
                assertTrue(title, ImprovementFlowUiTest.visible(ImprovementFlowUiTest.find(root, title)));
            assertNull(ImprovementFlowUiTest.find(root, "Improve area 5"));
            assertNull(ImprovementFlowUiTest.find(root, "Approve"));
            assertNull(ImprovementFlowUiTest.find(root, "Approve this work"));
            assertTrue(ImprovementFlowUiTest.visible(ImprovementFlowUiTest.find(root, "No released improvements with confirmed benefits yet.")));
        }
    }

    @Test public void sourceDetailsStayCollapsedAndIndependentPerFinding() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get(); JSONObject snapshot = fixture(); render(activity, snapshot);
            View root = activity.findViewById(android.R.id.content);
            JSONObject item = snapshot.getJSONObject("discovery").getJSONArray("items").getJSONObject(0);
            TextView details = ImprovementFlowUiTest.find(root, item.toString());
            assertFalse(ImprovementFlowUiTest.visible(details));
            ImprovementFlowUiTest.find(root, "Details: Improve area 0").performClick();
            assertTrue(ImprovementFlowUiTest.visible(details));
            assertTrue(details.isTextSelectable());
            render(activity, snapshot);
            assertTrue(ImprovementFlowUiTest.visible(ImprovementFlowUiTest.find(root, item.toString())));
        }
    }

    @Test public void missingCoverageAndPreparedChangesNeverClaimAchievedBenefits() throws Exception {
        assertEquals("Research status is not available yet.", ImprovementDashboard.coverage(null));
        assertEquals("No review recorded yet", ImprovementDashboard.areaStatus(new JSONObject().put("state", "invented")));
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            JSONObject snapshot = fixture(); snapshot.getJSONObject("development_status").put("status", "review_required");
            render(screen.get(), snapshot);
            View root = screen.get().findViewById(android.R.id.content);
            assertNotNull(ImprovementFlowUiTest.find(root, "Changes are ready for protected release review. They are not installed yet."));
            assertNotNull(ImprovementFlowUiTest.find(root, "No released improvements with confirmed benefits yet."));
        }
    }

    @Test public void readOnlyPaginationDoesNotMakeApprovalRequestsRetryable() {
        assertTrue(AutonomyPresentation.retryHttpFailure("/improvements?limit=5&offset=5"));
        for (String path : new String[]{"/improvements/approve", "/development/start", "/development/activate", "/development/publish", "/control"})
            assertFalse(path, AutonomyPresentation.retryHttpFailure(path));
    }

    @Test public void smallScreenAndLargeTextRemainScrollableWithAccessibleHeadings() throws Exception {
        RuntimeEnvironment.setFontScale(2f);
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            render(screen.get(), fixture());
            View root = screen.get().findViewById(android.R.id.content);
            RedesignNavigationUiTest.layout(root);
            for (String title : new String[]{"Researching", "Available improvements", "In progress", "Results"}) {
                TextView heading = ImprovementFlowUiTest.find(root, title);
                assertTrue(heading.isAccessibilityHeading());
                assertTrue(heading.getMeasuredHeight() >= heading.getLineHeight());
                assertTrue(heading.getRight() <= 320);
            }
            assertTrue(((ViewGroup) root).getChildAt(0) instanceof android.widget.ScrollView);
        } finally { RuntimeEnvironment.setFontScale(1f); }
    }

    private static void render(AutonomyActivity activity, JSONObject state) throws Exception {
        Field field = AutonomyActivity.class.getDeclaredField("state"); field.setAccessible(true); field.set(activity, state);
        Method method = AutonomyActivity.class.getDeclaredMethod("render", String.class); method.setAccessible(true);
        method.invoke(activity, (Object) null);
    }
}
