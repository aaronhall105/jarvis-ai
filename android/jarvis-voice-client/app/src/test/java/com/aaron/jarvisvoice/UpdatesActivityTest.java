package com.aaron.jarvisvoice;

import android.view.View;
import android.widget.ProgressBar;
import android.widget.TextView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class UpdatesActivityTest {
    @Test public void failedUpdateStaysVisibleAfterRefreshAndStopsProgress() throws Exception {
        try (ActivityController<UpdatesActivity> screen = Robolectric.buildActivity(UpdatesActivity.class).create()) {
            UpdatesActivity activity = screen.get();
            Field field = UpdatesActivity.class.getDeclaredField("progress"); field.setAccessible(true);
            ProgressBar progress = (ProgressBar) field.get(activity);
            progress.setVisibility(View.VISIBLE);
            Method error = UpdatesActivity.class.getDeclaredMethod("error", Exception.class); error.setAccessible(true);
            error.invoke(activity, new SecurityException("APK signing certificate does not match installed Jarvis"));
            org.robolectric.Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
            Method refresh = UpdatesActivity.class.getDeclaredMethod("refresh"); refresh.setAccessible(true); refresh.invoke(activity);
            field = UpdatesActivity.class.getDeclaredField("status"); field.setAccessible(true);
            assertEquals("Error: APK signing certificate does not match installed Jarvis", ((TextView) field.get(activity)).getText().toString());
            assertEquals(View.GONE, progress.getVisibility());
            assertEquals("", new UpdatePreferences(activity).verifiedManifest());
        }
    }
}
