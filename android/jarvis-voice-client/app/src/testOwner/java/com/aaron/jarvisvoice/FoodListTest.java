package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;

import static org.junit.Assert.*;

@org.robolectric.annotation.Config(sdk = 35)
@RunWith(RobolectricTestRunner.class)
public class FoodListTest {
    private JSONObject list(int size) throws Exception {
        JSONArray items = new JSONArray(), ids = new JSONArray();
        for (int i = 0; i < size; i++) {
            items.put("2 × bread");
            ids.put("id" + i);
        }
        return new JSONObject().put("shared", items).put("ids", ids);
    }

    @Test public void noTruncationOrSilentMerging() throws Exception {
        assertNull(FoodList.read(list(0)));
        for (int count : new int[]{1, 11, 50, 100}) {
            FoodList food = FoodList.read(list(count));
            assertEquals(count, food.items().length());
            assertEquals(count, food.text().split("\n").length);
            assertTrue(food.matches(FoodList.read(list(count))));
            assertFalse(food.text().contains("id0"));
        }
        assertNull(FoodList.read(list(101)));
    }

    @Test public void refuseAmbiguousOrChangedRows() throws Exception {
        assertNull(FoodList.read(new JSONObject()));
        for (String name : new String[]{" ", "A\nB", "A\u2028B", "A\u202eB", "a".repeat(161)}) {
            JSONObject snapshot = list(1);
            snapshot.getJSONArray("shared").put(0, name);
            assertNull(FoodList.read(snapshot));
        }
        JSONObject snapshot = list(2);
        FoodList reviewed = FoodList.read(snapshot);
        snapshot.getJSONArray("shared").put(0, "Oats");
        assertFalse(reviewed.matches(FoodList.read(snapshot)));
        snapshot.getJSONArray("ids").put(0, "id1");
        assertNull(FoodList.read(snapshot));
    }
}
