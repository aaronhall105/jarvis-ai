package com.aaron.jarvisvoice;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** One encrypted record. No index of sites or accounts is stored in the clear. */
final class OwnerVault {
    private static final String ALIAS = "jarvis.owner.v1";
    private static final int IV_LENGTH = 12;
    private final AtomicFile file;
    private byte[] stored;

    OwnerVault(Context context) {
        file = new AtomicFile(new File(context.getNoBackupFilesDir(), "owner.v1"));
    }

    private SecretKey key(boolean create) throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (store.containsAlias(ALIAS)) return (SecretKey) store.getKey(ALIAS, null);
        if (!create) throw new IllegalStateException();
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0,
                        KeyProperties.AUTH_BIOMETRIC_STRONG | KeyProperties.AUTH_DEVICE_CREDENTIAL)
                .build());
        return generator.generateKey();
    }

    static Cipher cipher(SecretKey key, byte[] input) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        if (input == null) {
            cipher.init(Cipher.ENCRYPT_MODE, key);
        } else {
            if (input.length <= IV_LENGTH + 16) throw new IllegalArgumentException();
            cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, input, 0, IV_LENGTH));
        }
        return cipher;
    }

    static byte[] seal(Cipher cipher, JSONObject value) throws Exception {
        byte[] iv = cipher.getIV();
        if (iv.length != IV_LENGTH) throw new IllegalStateException();
        byte[] plain = value.toString().getBytes(StandardCharsets.UTF_8);
        try {
            byte[] sealed = cipher.doFinal(plain);
            byte[] bytes = Arrays.copyOf(iv, iv.length + sealed.length);
            System.arraycopy(sealed, 0, bytes, iv.length, sealed.length);
            return bytes;
        } finally {
            Arrays.fill(plain, (byte) 0);
        }
    }

    static JSONObject open(Cipher cipher, byte[] bytes) throws Exception {
        byte[] plain = cipher.doFinal(bytes, IV_LENGTH, bytes.length - IV_LENGTH);
        try {
            JSONObject value = new JSONObject(new String(plain, StandardCharsets.UTF_8));
            value.getJSONArray("entries");
            return value;
        } finally {
            Arrays.fill(plain, (byte) 0);
        }
    }

    Cipher prepareUnlock() throws Exception {
        File base = file.getBaseFile();
        stored = base.exists() || new File(base + ".bak").exists() ? file.readFully() : null;
        return cipher(key(stored == null), stored);
    }

    JSONObject unlock(Cipher approved) throws Exception {
        if (stored != null) return open(approved, stored);
        JSONObject empty = new JSONObject().put("entries", new JSONArray());
        commit(approved, empty);
        return empty;
    }

    Cipher prepareCheck() throws Exception {
        byte[] bytes = file.readFully();
        if (stored == null || !Arrays.equals(bytes, stored)) throw new IllegalStateException();
        return cipher(key(false), bytes);
    }

    Cipher prepareSave() throws Exception {
        return cipher(key(false), null);
    }

    void commit(Cipher approved, JSONObject value) throws Exception {
        byte[] bytes = seal(approved, value);
        if (stored == null ? file.getBaseFile().exists() : !Arrays.equals(stored, file.readFully())) throw new IllegalStateException();
        FileOutputStream stream = file.startWrite();
        try {
            stream.write(bytes);
            file.finishWrite(stream);
        } catch (Exception failed) {
            file.failWrite(stream);
            throw failed;
        }
        if (!Arrays.equals(bytes, file.readFully())) throw new IllegalStateException();
        stored = bytes;
    }
}
