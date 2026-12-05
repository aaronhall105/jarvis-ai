package com.aaron.jarvisvoice;

import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class ImprovementFlowUiTest {
    @Test public void recoveryAndSetupAreDeliberateDisclosures() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get();
            render(activity);
            View root = activity.findViewById(android.R.id.content);
            assertFalse(visible(find(root, "Open existing development request")));
            find(root, "Previous requests and recovery").performClick();
            assertTrue(visible(find(root, "Open existing development request")));
            assertFalse(visible(find(root, "Set up operator controls")));
            find(root, "Advanced details").performClick();
            assertTrue(visible(find(root, "Set up operator controls")));
            render(activity);
            assertTrue(visible(find(root, "Set up operator controls")));
        }
    }

    @Test public void exactPreparationIsAccessibleAndLimitsAreVisibleBeforeAuthorization() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get();
            JSONObject envelope = DevelopmentProductTest.preparation();
            JSONObject request = new JSONObject(envelope.toString()).put("status", "ready")
                .put("affected_files", envelope.getJSONArray("allowed_paths"));
            set(activity, "developmentRequest", request);
            set(activity, "productKind", "prepare");
            set(activity, "productIdentity", "78");
            set(activity, "productPreview", new JSONObject().put("version", 3).put("status", "ready").put("request", envelope));
            render(activity);
            View root = activity.findViewById(android.R.id.content);
            assertTrue(visible(find(root, "Maximum cost: $1\nMaximum provider calls: 1\nMaximum execution time: 120 seconds")));
            assertTrue(visible(find(root, "Prepare this plan")));
            TextView exact = find(root, envelope.toString());
            assertFalse(visible(exact));
            find(root, "Exact preparation review").performClick();
            assertTrue(visible(exact));
            assertTrue(exact.isTextSelectable());
            assertNull(find(root, "Start approved work"));
        }
    }

    @Test public void completeProposalDiffAndEvidenceRemainAvailableEvenWithoutPublication() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get();
            JSONObject preview = DevelopmentProductTest.processProposal();
            JSONObject proposal = preview.getJSONObject("proposal");
            preview.put("request", JSONObject.NULL);
            set(activity, "productKind", "proposal");
            set(activity, "productIdentity", proposal.getString("task_id"));
            set(activity, "productPreview", preview);
            render(activity);
            View root = activity.findViewById(android.R.id.content);
            assertFalse(visible(find(root, proposal.getString("diff"))));
            find(root, "Check results and exact changes").performClick();
            assertTrue(visible(find(root, proposal.getString("diff"))));
            assertTrue(find(root, proposal.getString("diff")).isTextSelectable());
            assertTrue(visible(find(root, proposal.toString())));
            assertNull(find(root, "Send for review"));
        }
    }

    @Test public void unknownStatesNeverClaimSuccess() throws Exception {
        for (String state : new String[]{"expired", "blocked", "unavailable", "unknown", ""})
            assertEquals("Needs attention. Check the latest status", ImprovementLabels.status(new JSONObject().put("status", state)));
        assertEquals("Checking the changes", ImprovementLabels.status(new JSONObject().put("status", "review_pending")));
        assertEquals("This improvement did not pass the checks", ImprovementLabels.status(new JSONObject().put("status", "failed")));
    }

    @Test public void runningAndReviewStatesNeverOfferAnOldDevelopmentApproval() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get();
            JSONObject task = approval();
            for (String phase : new String[]{"running", "review_pending", "review_required", "failed"}) {
                set(activity, "state", new JSONObject().put("status", "STOPPED").put("development_task", task)
                    .put("development_status", new JSONObject().put("status", phase)));
                Method render = AutonomyActivity.class.getDeclaredMethod("render", String.class);
                render.setAccessible(true); render.invoke(activity, (Object) null);
                assertNull(find(activity.findViewById(android.R.id.content), "Approve this work"));
            }
        }
    }

    @Test public void duplicateApprovalConfirmationCannotSubmitAgain() throws Exception {
        try (ActivityController<AutonomyActivity> screen = Robolectric.buildActivity(AutonomyActivity.class).create()) {
            AutonomyActivity activity = screen.get();
            JSONObject task = approval();
            set(activity, "state", new JSONObject().put("development_task", task));
            Method confirm = AutonomyActivity.class.getDeclaredMethod("confirmDevelopment", JSONObject.class);
            confirm.setAccessible(true); confirm.invoke(activity, task);
            set(activity, "busy", true);
            Field client = AutonomyActivity.class.getDeclaredField("client"); client.setAccessible(true);
            Object original = client.get(activity);
            client.set(activity, null); // Any attempt to contact or sign would fail this test.
            try {
                org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog()
                    .getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick();
                org.robolectric.Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
            } finally { client.set(activity, original); }
        }
    }

    private static JSONObject approval() throws Exception {
        JSONObject task = DevelopmentProductTest.preparation();
        for (String field : new String[]{"candidate_id", "candidate_sha256", "evidence_sha256", "request_id"}) task.remove(field);
        return task.put("action", "approve_development").put("task_id", "00000000-0000-4000-8000-000000000001")
            .put("request_ref", "approval-78").put("parameters_sha256", "a".repeat(64));
    }

    private static void set(Object target, String name, Object value) throws Exception {
        Field field = target.getClass().getDeclaredField(name); field.setAccessible(true); field.set(target, value);
    }
    private static void render(AutonomyActivity activity) throws Exception {
        set(activity, "state", new JSONObject().put("status", "STOPPED"));
        Method method = AutonomyActivity.class.getDeclaredMethod("render", String.class);
        method.setAccessible(true); method.invoke(activity, (Object) null);
    }
    static TextView find(View view, String text) {
        if (view instanceof TextView && text.contentEquals(((TextView) view).getText())) return (TextView) view;
        if (view instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) view).getChildCount(); i++) {
            TextView found = find(((ViewGroup) view).getChildAt(i), text);
            if (found != null) return found;
        }
        return null;
    }
    static boolean visible(View view) {
        if (view == null) return false;
        for (View current = view; current != null; current = current.getParent() instanceof View ? (View) current.getParent() : null)
            if (current.getVisibility() != View.VISIBLE) return false;
        return true;
    }
}
