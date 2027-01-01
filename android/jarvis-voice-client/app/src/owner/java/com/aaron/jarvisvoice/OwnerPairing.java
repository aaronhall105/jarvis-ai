package com.aaron.jarvisvoice;

import android.content.Context;
import android.net.Uri;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;

import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** No token in links. A link alone neither grants access nor initiates a request. */
final class OwnerPairing {
    private OwnerPairing() {}

    static String savedMobileToken(Context context) throws Exception {
        // Read just the established mobile credential. Never initialise or migrate legacy settings.
        String entry = context.getSharedPreferences("jarvis_voice_settings", Context.MODE_PRIVATE)
                .getString("mobile_voice_token", "");
        if (entry.isEmpty()) return "";
        String[] record = entry.split(":", 2);
        if (record.length != 2) return "";
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias("jarvis_voice_token_v1710")) return "";
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, store.getKey("jarvis_voice_token_v1710", null),
                new GCMParameterSpec(128, Base64.decode(record[0], Base64.NO_WRAP)));
        return new String(cipher.doFinal(Base64.decode(record[1], Base64.NO_WRAP)),
                StandardCharsets.UTF_8).trim();
    }

    static String verify(String address, String proof, String token) throws Exception {
        if (token.length() < 32 || address == null || proof == null || !proof.matches("[a-f0-9]{64}")
                || !address.matches("https://[a-z0-9-]+[.][a-z0-9.-]+[.]ts[.]net:[0-9]{1,5}")
                || !OwnerCore.origin(address).toString().equals(address + "/")) {
            throw new IllegalArgumentException();
        }
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(token.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        byte[] expected = mac.doFinal(("jarvis-owner-origin-v1\n" + address).getBytes(StandardCharsets.UTF_8));
        byte[] received = new byte[32];
        for (int i = 0; i < received.length; i++) {
            received[i] = (byte) Integer.parseInt(proof.substring(i*2, i*2+2), 16);
        }
        if (!MessageDigest.isEqual(expected, received)) throw new IllegalArgumentException();
        return address;
    }

    static boolean isInvite(Uri uri) {
        return uri != null && "jarvis".equals(uri.getScheme()) && "owner".equals(uri.getAuthority())
                && "/connect".equals(uri.getPath()) && uri.getFragment() == null;
    }
}
