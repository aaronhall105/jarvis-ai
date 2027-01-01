package com.aaron.jarvisvoice;

import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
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
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.TimeUnit;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=35)
@LooperMode(LooperMode.Mode.PAUSED)
public class ConnectionReproduction {
    private static boolean contains(View v,String match){
        if (v instanceof TextView label && label.getText().toString().contains(match)) return true;
        if (v instanceof ViewGroup group) for(int n=0;n<group.getChildCount();n++)
            if(contains(group.getChildAt(n),match))return true;
        return false;
    }
    private static Field field(String name)throws Exception{
        Field field=OwnerActivity.class.getDeclaredField(name);
        field.setAccessible(true);
        return field;
    }
    @Test public void savedManualPortCannotBypassDiscovery() throws Exception {
        try(var screen=Robolectric.buildActivity(OwnerActivity.class).setup()){
            OwnerActivity owner=screen.get();
            String addr="https://192.0.2.8:8000";
            field("data").set(owner,new JSONObject().put("entries",new JSONArray())
                .put("origin",addr).put("mobile","fixture".repeat(8)));
            field("tab").set(owner,1);
            Method connect=OwnerActivity.class.getDeclaredMethod("connect");
            connect.setAccessible(true);
            connect.invoke(owner);
            ((ExecutorService)field("worker").get(owner)).submit(()->{}).get(9,TimeUnit.SECONDS);
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            View root=owner.getWindow().getDecorView();
            assertFalse(contains(root,addr));
            assertFalse(field("autoConnected").getBoolean(owner));
            assertNull(field("core").get(owner));
            assertFalse(contains(root,"Check the address, access and connection."));
            assertTrue(contains(root,"Try again"));
        }
    }
}
