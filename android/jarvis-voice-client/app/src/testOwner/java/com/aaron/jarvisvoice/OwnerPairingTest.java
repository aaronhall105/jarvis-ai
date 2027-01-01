package com.aaron.jarvisvoice;

import static org.junit.Assert.*;

import java.nio.charset.StandardCharsets;
import java.util.Locale;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import org.junit.Test;

public class OwnerPairingTest {
    private static final String ORIGIN = "https://core.example.ts.net:18811";
    private static final String SECRET = "synthetic".repeat(5);

    private static String signature(String address) throws Exception {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(SECRET.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        StringBuilder result = new StringBuilder();
        for (byte b : m.doFinal(("jarvis-owner-origin-v1\n" + address).getBytes(StandardCharsets.UTF_8))) {
            result.append(String.format(Locale.ROOT, "%02x", b & 255));
        }
        return result.toString();
    }

    @Test public void bindsToAddressAndExistingCredential() throws Exception {
        String proof = signature(ORIGIN);
        assertEquals(ORIGIN, OwnerPairing.verify(ORIGIN, proof, SECRET));
        assertThrows(IllegalArgumentException.class, () -> OwnerPairing.verify(ORIGIN, proof, ""));
        assertThrows(IllegalArgumentException.class, () -> OwnerPairing.verify(ORIGIN, proof, SECRET + "x"));
        assertThrows(IllegalArgumentException.class,
                () -> OwnerPairing.verify(ORIGIN.replace("core.", "other."), proof, SECRET));
        assertThrows(IllegalArgumentException.class, () -> OwnerPairing.verify(ORIGIN + "1", proof, SECRET));
    }

    @Test public void cannotUseForeignHostOrPath() {
        for (String url : new String[]{ORIGIN + "/a", ORIGIN.replace("https:", "http:"),
                ORIGIN.replace(".ts.net", ".example"), ORIGIN + "?q=x", ORIGIN.replace("core", "a@core")}) {
            assertThrows(IllegalArgumentException.class, () -> OwnerPairing.verify(url, signature(url), SECRET));
        }
    }
}
