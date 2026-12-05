package com.aaron.jarvisvoice;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Insets;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.EditText;
import android.widget.TextView;
import androidx.work.Configuration;
import androidx.work.WorkManager;
import java.lang.reflect.Field;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlertDialog;
import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35, qualifiers = "w320dp-h640dp-mdpi")
public class RedesignNavigationUiTest {
    @Before public void setup() {
        RuntimeEnvironment.getApplication().getSharedPreferences("jarvis_voice_settings", Context.MODE_PRIVATE)
            .edit().clear().commit();
        try { WorkManager.getInstance(RuntimeEnvironment.getApplication()); }
        catch (IllegalStateException missing) { WorkManager.initialize(RuntimeEnvironment.getApplication(), new Configuration.Builder().build()); }
    }

    @Test public void primaryScreensHaveOneBottomNavigationWithAccessibleTargetsAtLargeFont() {
        RuntimeEnvironment.setFontScale(2f);
        try {
            for (Class<? extends Activity> type : new Class[]{HomeActivity.class, MainActivity.class, TasksActivity.class, SettingsActivity.class}) {
                try (ActivityController<? extends Activity> screen = Robolectric.buildActivity(type).create()) {
                    View root = screen.get().findViewById(android.R.id.content);
                    layout(root);
                    assertEquals(1, countDescription(root, "Primary navigation"));
                    ViewGroup navigation = (ViewGroup) description(root, "Primary navigation");
                    for (JarvisAppShell.Destination destination : JarvisAppShell.Destination.values()) {
                        TextView tab = navigation.findViewWithTag(destination);
                        assertNotNull(tab);
                        assertTrue(tab.getMeasuredWidth() >= 48);
                        assertTrue(tab.getMeasuredHeight() >= 48);
                        assertNotNull(tab.getContentDescription());
                        assertNotNull(tab.getCompoundDrawables()[0]);
                        assertTrue(tab.getRight() <= ((View) tab.getParent()).getWidth());
                        assertEquals("Large type labels must fit without breaking words", 1, tab.getLineCount());
                        assertTrue(tab.getLayout().getHeight() + tab.getCompoundPaddingTop()
                            + tab.getCompoundPaddingBottom() <= tab.getHeight());
                    }
                    ViewGroup page = (ViewGroup) navigation.getParent();
                    assertSame(navigation, page.getChildAt(page.getChildCount() - 1));
                }
            }
        } finally { RuntimeEnvironment.setFontScale(1f); }
    }

    @Test public void keyboardHidesNavigationAndSystemInsetsAreAppliedOnce() {
        try (ActivityController<MainActivity> screen = Robolectric.buildActivity(MainActivity.class).create()) {
            ViewGroup container = screen.get().findViewById(android.R.id.content);
            View page = container.getChildAt(0);
            View nav = description(page, "Primary navigation");
            page.dispatchApplyWindowInsets(new WindowInsets.Builder()
                .setInsets(WindowInsets.Type.systemBars(), Insets.of(7, 24, 9, 20))
                .setInsets(WindowInsets.Type.ime(), Insets.of(0, 0, 0, 240)).build());
            assertEquals(View.GONE, nav.getVisibility());
            page.dispatchApplyWindowInsets(new WindowInsets.Builder()
                .setInsets(WindowInsets.Type.systemBars(), Insets.of(7, 24, 9, 20))
                .setInsets(WindowInsets.Type.ime(), Insets.NONE).build());
            assertEquals(View.VISIBLE, nav.getVisibility());
            assertEquals(20, nav.getPaddingBottom());
            assertEquals(23, nav.getPaddingLeft());
            assertEquals(25, nav.getPaddingRight());
        }
    }

    @org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.NATIVE)
    @Test public void largeTypeWelcomeIsFullyLaidOutAndScrollableInShortViewport() throws Exception {
        RuntimeEnvironment.setFontScale(2f);
        try (ActivityController<MainActivity> screen = Robolectric.buildActivity(MainActivity.class).create()) {
            View root = screen.get().findViewById(android.R.id.content);
            Field empty = MainActivity.class.getDeclaredField("emptyState"); empty.setAccessible(true);
            android.widget.ScrollView scroll = (android.widget.ScrollView) empty.get(screen.get());
            for (int height : new int[]{640, 440}) {
                root.measure(View.MeasureSpec.makeMeasureSpec(320, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY));
                root.layout(0, 0, 320, height);
                ViewGroup copy = (ViewGroup) scroll.getChildAt(0);
                assertTrue(copy.getTop() >= 0);
                for (int i = 0; i < copy.getChildCount(); i++) {
                    TextView text = (TextView) copy.getChildAt(i);
                    assertTrue(text.getTop() >= 0);
                    assertTrue(text.getBottom() <= copy.getHeight());
                    assertTrue(text.getLayout().getHeight() + text.getCompoundPaddingTop()
                        + text.getCompoundPaddingBottom() <= text.getHeight());
                }
                scroll.scrollTo(0, copy.getHeight());
                assertTrue(copy.getHeight() <= scroll.getHeight() + scroll.getScrollY());
            }
        } finally { RuntimeEnvironment.setFontScale(1f); }
    }

    @org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.NATIVE)
    @Test public void selectedVoiceWrapsWithoutLosingItsFullNameAtLargeType() throws Exception {
        RuntimeEnvironment.setFontScale(2f);
        try (ActivityController<SettingsActivity> screen = Robolectric.buildActivity(SettingsActivity.class).create()) {
            layout(screen.get().findViewById(android.R.id.content));
            Field field = SettingsActivity.class.getDeclaredField("voice"); field.setAccessible(true);
            android.widget.Spinner voice = (android.widget.Spinner) field.get(screen.get());
            TextView selected = (TextView) voice.getSelectedView();
            assertTrue(selected.getLineCount() > 1);
            for (int line = 0; line < selected.getLineCount(); line++) {
                assertEquals(0, selected.getLayout().getEllipsisCount(line));
            }
            assertTrue(selected.getLayout().getHeight() + selected.getCompoundPaddingTop()
                + selected.getCompoundPaddingBottom() <= selected.getHeight());
            assertEquals(0, voice.getSelectedItemPosition());
        } finally { RuntimeEnvironment.setFontScale(1f); }
    }

    @Test public void unsavedSettingsAreVisibleAndNavigationRequiresDiscardDecision() throws Exception {
        try (ActivityController<SettingsActivity> screen = Robolectric.buildActivity(SettingsActivity.class).create()) {
            SettingsActivity activity = screen.get();
            View root = activity.findViewById(android.R.id.content);
            assertNotNull(ImprovementFlowUiTest.find(root, "No unsaved changes"));
            Field name = SettingsActivity.class.getDeclaredField("userName"); name.setAccessible(true);
            ((EditText) name.get(activity)).setText("Changed name");
            assertNotNull(ImprovementFlowUiTest.find(root, "Unsaved changes · Tap Save changes"));
            description(root, "Home").performClick();
            assertNull(shadowOf(activity).getNextStartedActivity());
            AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).performClick();
            shadowOf(android.os.Looper.getMainLooper()).idle();
            assertFalse(activity.isFinishing());
            description(root, "Home").performClick();
            ShadowAlertDialog.getLatestAlertDialog().getButton(AlertDialog.BUTTON_POSITIVE).performClick();
            shadowOf(android.os.Looper.getMainLooper()).idle();
            assertEquals(HomeActivity.class.getName(), shadowOf(activity).getNextStartedActivity().getComponent().getClassName());
        }
    }

    @org.robolectric.annotation.GraphicsMode(org.robolectric.annotation.GraphicsMode.Mode.NATIVE)
    @Test public void settingsAndActivityControlsHaveAccessibleTouchTargets() {
        for (float scale : new float[]{1f, 2f}) {
            RuntimeEnvironment.setFontScale(scale);
            try {
                for (Class<? extends Activity> type : new Class[]{SettingsActivity.class, ProactiveActivity.class, ChatHistoryActivity.class}) {
                    try (ActivityController<? extends Activity> screen = Robolectric.buildActivity(type).create()) {
                        View root = screen.get().findViewById(android.R.id.content);
                        layout(root);
                        assertControlTargets(root);
                    }
                }
            } finally { RuntimeEnvironment.setFontScale(1f); }
        }
    }

    private static void assertControlTargets(View view) {
        if (view.getVisibility() != View.VISIBLE) return;
        if (view instanceof android.widget.CompoundButton || view instanceof android.widget.SeekBar
                || view instanceof EditText) {
            assertTrue(view.getClass().getSimpleName() + " needs 48 dp width", view.getMeasuredWidth() >= 48);
            assertTrue(view.getClass().getSimpleName() + " needs 48 dp height", view.getMeasuredHeight() >= 48);
        }
        if (view instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) view).getChildCount(); i++) {
            assertControlTargets(((ViewGroup) view).getChildAt(i));
        }
    }

    @Test public void backDispatcherProtectsUnsavedSettingsAndCleanBackStillReturns() throws Exception {
        try (ActivityController<SettingsActivity> screen = Robolectric.buildActivity(SettingsActivity.class).create().start()) {
            SettingsActivity activity = screen.get();
            Field name = SettingsActivity.class.getDeclaredField("userName"); name.setAccessible(true);
            ((EditText) name.get(activity)).setText("A different name");
            activity.getOnBackPressedDispatcher().onBackPressed();
            assertNotNull(ShadowAlertDialog.getLatestAlertDialog());
            assertFalse(activity.isFinishing());
            ShadowAlertDialog.getLatestAlertDialog().getButton(AlertDialog.BUTTON_NEGATIVE).performClick();
            shadowOf(android.os.Looper.getMainLooper()).idle();
        }
        try (ActivityController<SettingsActivity> screen = Robolectric.buildActivity(SettingsActivity.class).create().start()) {
            screen.get().getOnBackPressedDispatcher().onBackPressed();
            assertTrue(screen.get().isFinishing());
        }
    }

    @Test public void tasksOpenImprovementFlowAndConversationMenuRetainsClearConfirmation() {
        try (ActivityController<TasksActivity> screen = Robolectric.buildActivity(TasksActivity.class).create()) {
            ImprovementFlowUiTest.find(screen.get().findViewById(android.R.id.content), "Improve Jarvis").performClick();
            assertEquals(AutonomyActivity.class.getName(), shadowOf(screen.get()).getNextStartedActivity().getComponent().getClassName());
        }
        try (ActivityController<MainActivity> screen = Robolectric.buildActivity(MainActivity.class).create()) {
            description(screen.get().findViewById(android.R.id.content), "Conversation menu").performClick();
            AlertDialog menu = ShadowAlertDialog.getLatestAlertDialog();
            assertEquals("Clear current chat", menu.getListView().getAdapter().getItem(1));
            menu.getListView().performItemClick(null, 1, 1);
            assertNotNull(ImprovementFlowUiTest.find(org.robolectric.shadows.ShadowDialog.getLatestDialog()
                .findViewById(android.R.id.content), "Clear this chat?"));
            assertFalse(screen.get().isFinishing());
        }
    }

    static void layout(View root) {
        root.measure(View.MeasureSpec.makeMeasureSpec(320, View.MeasureSpec.EXACTLY),
            View.MeasureSpec.makeMeasureSpec(640, View.MeasureSpec.EXACTLY));
        root.layout(0, 0, 320, 640);
    }
    static View description(View root, String value) {
        if (value.contentEquals(root.getContentDescription() == null ? "" : root.getContentDescription())) return root;
        if (root instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) root).getChildCount(); i++) {
            View found = description(((ViewGroup) root).getChildAt(i), value); if (found != null) return found;
        }
        return null;
    }
    private static int countDescription(View view, String value) {
        int count = value.contentEquals(view.getContentDescription() == null ? "" : view.getContentDescription()) ? 1 : 0;
        if (view instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) view).getChildCount(); i++) count += countDescription(((ViewGroup) view).getChildAt(i), value);
        return count;
    }
}
