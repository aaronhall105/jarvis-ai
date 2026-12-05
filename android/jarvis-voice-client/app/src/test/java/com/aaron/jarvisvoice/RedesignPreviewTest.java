package com.aaron.jarvisvoice;

import android.app.Activity;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.view.View;
import androidx.work.Configuration;
import androidx.work.WorkManager;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import static org.junit.Assert.*;

/** Native Android view renders with test data, never an installed-app screenshot. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35, qualifiers = "w320dp-h640dp-mdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class RedesignPreviewTest {
    @Test public void captureSmallPhoneAndLargeTypePreviews() throws Exception {
        RuntimeEnvironment.getApplication().getSharedPreferences("jarvis_voice_settings", Context.MODE_PRIVATE)
            .edit().clear().commit();
        try { WorkManager.getInstance(RuntimeEnvironment.getApplication()); }
        catch (IllegalStateException missing) { WorkManager.initialize(RuntimeEnvironment.getApplication(), new Configuration.Builder().build()); }
        for (float scale : new float[]{1f, 2f}) {
            RuntimeEnvironment.setFontScale(scale);
            for (Class<? extends Activity> type : new Class[]{HomeActivity.class, MainActivity.class,
                    TasksActivity.class, SettingsActivity.class, AutonomyActivity.class,
                    ChatHistoryActivity.class, ProactiveActivity.class, IntegrationsActivity.class,
                    UpdatesActivity.class, ImprovementsActivity.class}) {
                try (ActivityController<? extends Activity> screen = Robolectric.buildActivity(type).create()) {
                    Activity activity = screen.get();
                    if (activity instanceof ChatHistoryActivity || activity instanceof ProactiveActivity
                            || activity instanceof IntegrationsActivity || activity instanceof ImprovementsActivity) {
                        assertNotNull(RedesignNavigationUiTest.description(activity.findViewById(android.R.id.content), "Back"));
                    }
                    if (activity instanceof HomeActivity) {
                        Method fixture = HomeExperienceUiTest.class.getDeclaredMethod("fixture"); fixture.setAccessible(true);
                        Method render = HomeActivity.class.getDeclaredMethod("render", HomeExperience.class, boolean.class, long.class);
                        render.setAccessible(true);
                        render.invoke(activity, HomeExperience.fromJson((JSONObject) fixture.invoke(null)), true, System.currentTimeMillis());
                    }
                    if (activity instanceof TasksActivity) {
                        Method fixture = PremiumShellAndInputTest.class.getDeclaredMethod("smartInbox"); fixture.setAccessible(true);
                        Method render = TasksActivity.class.getDeclaredMethod("render", java.util.List.class, JSONObject.class, boolean.class, long.class);
                        render.setAccessible(true);
                        render.invoke(activity, java.util.List.of(TaskItem.fromJson((JSONObject) fixture.invoke(null))),
                            new JSONObject().put("ACTIVE", 1), true, System.currentTimeMillis());
                    }
                    if (activity instanceof AutonomyActivity) {
                        Field state = AutonomyActivity.class.getDeclaredField("state"); state.setAccessible(true);
                        state.set(activity, new JSONObject().put("status", "STOPPED").put("development_status", new JSONObject().put("status", "idle")));
                        Field request = AutonomyActivity.class.getDeclaredField("developmentRequest"); request.setAccessible(true);
                        request.set(activity, new JSONObject().put("goal", "Make my conversations easier to follow.").put("status", "needs_review"));
                        Method render = AutonomyActivity.class.getDeclaredMethod("render", String.class); render.setAccessible(true);
                        render.invoke(activity, (Object) null);
                    }
                    View root = activity.findViewById(android.R.id.content);
                    ((android.view.ViewGroup) root).getChildAt(0).dispatchApplyWindowInsets(new android.view.WindowInsets.Builder()
                        .setInsets(android.view.WindowInsets.Type.systemBars(), android.graphics.Insets.of(0, 24, 0, 24)).build());
                    RedesignNavigationUiTest.layout(root);
                    root.getViewTreeObserver().dispatchOnPreDraw();
                    Bitmap bitmap = Bitmap.createBitmap(320, 640, Bitmap.Config.ARGB_8888);
                    Canvas canvas = new Canvas(bitmap); canvas.drawColor(android.graphics.Color.WHITE); root.draw(canvas);
                    File directory = new File("build/reports/ui-previews"); assertTrue(directory.isDirectory() || directory.mkdirs());
                    File file = new File(directory, type.getSimpleName() + (scale > 1 ? "-large-type" : "-small-phone") + ".png");
                    try (FileOutputStream out = new FileOutputStream(file)) { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)); }
                    bitmap.recycle();
                }
            }
        }
        RuntimeEnvironment.setFontScale(1f);
    }
}
