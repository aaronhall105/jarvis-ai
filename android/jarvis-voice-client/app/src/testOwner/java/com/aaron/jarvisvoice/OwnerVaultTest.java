package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Arrays;

import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;

import static org.junit.Assert.*;

public class OwnerVaultTest {
    private static JSONObject sample() throws Exception {
        return new JSONObject().put("entries", new JSONArray().put(new JSONObject()
                .put("site", "fixture.example").put("user", "example-user").put("password", "synthetic value")));
    }

    @Test public void encryptedRoundTripHidesAllFieldsAndRandomisesIv() throws Exception {
        SecretKey key = KeyGenerator.getInstance("AES").generateKey();
        byte[] sealed = OwnerVault.seal(OwnerVault.cipher(key, null), sample());
        assertFalse(Arrays.equals(sealed, OwnerVault.seal(OwnerVault.cipher(key, null), sample())));
        String raw = new String(sealed, StandardCharsets.ISO_8859_1);
        for (String s : ListHolder.FIELDS) assertFalse(raw.contains(s));
        assertEquals(sample().toString(), OwnerVault.open(OwnerVault.cipher(key, sealed), sealed).toString());
    }

    @Test public void rejectsTamperingTruncationAndWrongKey() throws Exception {
        SecretKey key = KeyGenerator.getInstance("AES").generateKey();
        SecretKey other = KeyGenerator.getInstance("AES").generateKey();
        byte[] value = OwnerVault.seal(OwnerVault.cipher(key, null), sample());
        assertThrows(GeneralSecurityException.class, () -> OwnerVault.open(OwnerVault.cipher(other, value), value));
        assertThrows(IllegalArgumentException.class, () -> OwnerVault.cipher(key, new byte[12]));
        value[15] ^= 1;
        assertThrows(GeneralSecurityException.class, () -> OwnerVault.open(OwnerVault.cipher(key, value), value));
    }

    private static final class ListHolder {
        static final String[] FIELDS = {"fixture.example", "example-user", "synthetic value"};
    }
}
