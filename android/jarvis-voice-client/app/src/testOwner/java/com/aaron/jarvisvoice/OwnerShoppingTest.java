package com.aaron.jarvisvoice;

import static org.junit.Assert.*;

import java.io.File;
import java.nio.file.Files;
import java.time.LocalDate;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=35)
public class OwnerShoppingTest {
    @Test public void websitePathsAndLegacyEntries() throws Exception {
        JSONArray entries = new JSONArray().put(new JSONObject().put("site","Tesco").put("user","fixture"));
        assertEquals(Website.TESCO, Website.legacyLink(entries.getJSONObject(0)));
        assertEquals("https://example.test/shop", Website.link("Example.test/shop"));
        for (String input : new String[]{"http://example.test", "https://user@example.test",
                "example.test?key=value", "javascript:alert(1)", "/path", "example.test#fragment"}) {
            assertThrows(IllegalArgumentException.class, () -> Website.link(input));
        }
        assertThrows(IllegalArgumentException.class, () -> Website.put(entries,-1,Website.TESCO,"fixture","test"));
        Website.put(entries,0,Website.TESCO,"fixture","updated");
        assertEquals(1,entries.length());
        assertEquals("Tesco",entries.getJSONObject(0).getString("site"));
    }

    @Test public void encryptedWebsiteSurvivesDiskReadback() throws Exception {
        var app = RuntimeEnvironment.getApplication();
        var vault = new OwnerVault(app);
        SecretKey key = KeyGenerator.getInstance("AES").generateKey();
        JSONArray entries = new JSONArray();
        Website.put(entries,-1,Website.TESCO,"fixture","synthetic");
        JSONObject value = new JSONObject().put("entries",entries);
        vault.commit(OwnerVault.cipher(key,null), value);
        byte[] raw = Files.readAllBytes(new File(app.getNoBackupFilesDir(),"owner.v1").toPath());
        assertEquals(value.toString(),OwnerVault.open(OwnerVault.cipher(key,raw),raw).toString());
    }

    @Test public void estimatesAreBoundToListAndShop() throws Exception {
        JSONArray items = new JSONArray().put("Tea").put("Milk");
        var partial = ShoppingEstimate.calculate(items,new String[]{"£2.10",""},"");
        assertEquals("Known costs · £2.10",partial.getString("summary"));
        var estimate = ShoppingEstimate.calculate(items,new String[]{"2.10","1.2"},"3.50");
        assertEquals("Estimated total · £6.80",estimate.getString("summary"));
        JSONObject data = new JSONObject().put(ShoppingEstimate.key(true),estimate);
        assertSame(estimate,ShoppingEstimate.current(data,true,items));
        assertNull(ShoppingEstimate.current(data,false,items));
        assertNull(ShoppingEstimate.current(data,true,items.put("Bread")));
        for (String input : new String[]{"1.001","-5","free"}) {
            assertThrows(IllegalArgumentException.class, () -> ShoppingEstimate.pence(input));
        }
    }

    @Test public void onlyUnambiguousLondonSlotsCanPrefillReview() {
        assertEquals(13,DeliverySlot.read("Tue 3rd August 2027 1pm to 2pm").start.getHour());
        assertEquals(30,DeliverySlot.read("2027-01-09 10:30 – 11:30").end.getMinute());
        assertEquals(29,DeliverySlot.read("29/2/2028 9am-11am").end.getDayOfMonth());
        for (String input : new String[]{"2027-03-28 01:30-03:00", "31/10/2027 01:00-03:00",
                "28 Feb 2027 11:00-09:00","29 Feb 2027 11:00-12:00","2027-01-01 8-9pm",
                "1 Jan 2027 10:00-11:00 or 12:00-13:00","2027-01-01 2027-01-02 10:00-11:00",
                "a".repeat(8193) + " 2027-01-01 09:00-10:00"}) {
            assertNull(DeliverySlot.read(input));
        }
    }

    @Test public void localMidnightIsExclusiveEvenAcrossClockChange() throws Exception {
        JSONObject event = new JSONObject().put("start","2027-03-27T23:00Z").put("end","2027-03-28T23:00Z");
        assertTrue(OwnerActivity.overlaps(event,LocalDate.parse("2027-03-27")));
        assertTrue(OwnerActivity.overlaps(event,LocalDate.parse("2027-03-28")));
        assertFalse(OwnerActivity.overlaps(event,LocalDate.parse("2027-03-29")));
    }
}
