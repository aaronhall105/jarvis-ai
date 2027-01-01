package com.aaron.jarvisvoice;

import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.Proxy;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Collections;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;

/** Addresses are only routing hints. All requests retain the original TLS host. */
final class OwnerRoute {
    static final int PORT = 18811;
    private static final SecureRandom RANDOM = new SecureRandom();
    final String origin;
    final InetAddress address;
    final String remote;
    final boolean home;

    private OwnerRoute(String origin, InetAddress address, String remote, boolean home) {
        this.origin = origin;
        this.address = address;
        this.remote = remote;
        this.home = home;
    }

    static boolean supported(String origin) {
        return origin != null && origin.length() < 250
                && origin.matches("https://[a-z0-9-]+[.][a-z0-9.-]+[.]ts[.]net:18811")
                && OwnerCore.origin(origin).toString().equals(origin + "/");
    }

    static InetAddress privateIp(String ip, boolean lan) throws IOException {
        if (!ip.matches("[0-9]{1,3}([.][0-9]{1,3}){3}")) throw new IOException();
        byte[] raw = new byte[4];
        int i = 0;
        for (String octet : ip.split("[.]")) {
            int part = Integer.parseInt(octet);
            if (part > 255) throw new IOException();
            raw[i++] = (byte) part;
        }
        InetAddress address = InetAddress.getByAddress(raw);
        if (!address.getHostAddress().equals(ip) ||
                !(lan ? address.isSiteLocalAddress() : raw[0] == 100 && (raw[1] & 192) == 64)) {
            throw new IOException();
        }
        return address;
    }

    static OwnerRoute away(String origin, String ip) throws IOException {
        if (!supported(origin)) throw new IOException();
        return new OwnerRoute(origin, privateIp(ip, false), ip, false);
    }

    private static byte[] mac(byte[] key, String text) throws Exception {
        Mac hash = Mac.getInstance("HmacSHA256");
        hash.init(new SecretKeySpec(key, "HmacSHA256"));
        return hash.doFinal(text.getBytes(StandardCharsets.US_ASCII));
    }

    private static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder();
        for (byte b : bytes) out.append(Integer.toHexString((b & 255) | 256).substring(1));
        return out.toString();
    }

    static final class Probe {
        private final byte[] key;
        private final String challenge;

        Probe(String token) throws Exception {
            if (token.length() < 32) throw new IllegalArgumentException();
            key = mac(token.getBytes(StandardCharsets.UTF_8), "jarvis-owner-discovery-v1");
            byte[] random = new byte[16];
            RANDOM.nextBytes(random);
            challenge = "J1 " + System.currentTimeMillis() / 1000 + " " + hex(random);
        }

        byte[] packet() throws Exception {
            return (challenge + " " + hex(mac(key, challenge))).getBytes(StandardCharsets.US_ASCII);
        }

        OwnerRoute decode(String text, InetAddress sender) throws Exception {
            String[] parts = text.split(" ", -1);
            if (parts.length != 7 || !text.startsWith(challenge + " ")) throw new IOException();
            String body = text.substring(0, text.lastIndexOf(' '));
            if (!MessageDigest.isEqual(hex(mac(key, body)).getBytes(StandardCharsets.US_ASCII),
                    parts[6].getBytes(StandardCharsets.US_ASCII)) || !supported(parts[3])
                    || !privateIp(parts[4], true).equals(sender)) throw new IOException();
            privateIp(parts[5], false);
            return new OwnerRoute(parts[3], sender, parts[5], true);
        }
    }

    // Query only the VPN's own resolver, through a socket bound to that VPN.
    static byte[] question(String host) throws IOException {
        if (!supported("https://" + host + ":" + PORT)) throw new IOException();
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        DataOutputStream out = new DataOutputStream(bytes);
        out.writeShort(RANDOM.nextInt(65536));
        out.writeShort(0x0100);
        out.writeShort(1);
        out.write(new byte[6]);
        for (String label : host.split("[.]")) {
            if (label.length() > 63 || label.isEmpty()) throw new IOException();
            out.writeByte(label.length());
            out.writeBytes(label);
        }
        out.writeByte(0);
        out.writeShort(1);
        out.writeShort(1);
        return bytes.toByteArray();
    }

    static String answer(byte[] query, byte[] reply) throws IOException {
        ByteBuffer in = ByteBuffer.wrap(reply);
        if (reply.length < query.length + 16 || in.getShort() != ByteBuffer.wrap(query).getShort()
                || (in.getShort() & 0xfa0f) != 0x8000 || in.getShort() != 1 || in.getShort() < 1
                || !Arrays.equals(Arrays.copyOfRange(query, 12, query.length),
                        Arrays.copyOfRange(reply, 12, query.length))) throw new IOException();
        in.position(query.length);
        // Accept only an exact question echo and a first IN A record for that same name.
        if (in.getShort(query.length) == (short) 0xc00c) in.getShort();
        else {
            byte[] name = Arrays.copyOfRange(query, 12, query.length - 4);
            if (in.remaining() < name.length + 14) throw new IOException();
            byte[] value = new byte[name.length];
            in.get(value);
            if (!Arrays.equals(name, value)) throw new IOException();
        }
        if (in.getShort() != 1 || in.getShort() != 1) throw new IOException();
        in.getInt();
        if (in.getShort() != 4) throw new IOException();
        byte[] ip = new byte[4];
        in.get(ip);
        String value = InetAddress.getByAddress(ip).getHostAddress();
        privateIp(value, false);
        return value;
    }

    static String resolve(DatagramSocket vpn, String host) throws IOException {
        vpn.connect(InetAddress.getByAddress(new byte[]{100,100,100,100}), 53);
        vpn.setSoTimeout(1200);
        byte[] query = question(host);
        vpn.send(new DatagramPacket(query, query.length));
        DatagramPacket packet = new DatagramPacket(new byte[1500], 1500);
        vpn.receive(packet);
        return answer(query, Arrays.copyOf(packet.getData(), packet.getLength()));
    }

    OkHttpClient client(OkHttpClient.Builder builder) {
        String host = OwnerCore.origin(origin).host();
        return builder.proxy(Proxy.NO_PROXY).dns(name -> {
            if (!host.equals(name)) throw new java.net.UnknownHostException();
            return Collections.singletonList(address);
        }).retryOnConnectionFailure(false).followRedirects(false).followSslRedirects(false)
                .connectTimeout(2200, TimeUnit.MILLISECONDS).callTimeout(4, TimeUnit.SECONDS).build();
    }

    OwnerCore verify(OkHttpClient client, String token) throws Exception {
        // No credentials, cookies or redirects on this probe.
        Request request = new Request.Builder().url(origin + "/connect.html").build();
        try (Response r = client.newCall(request).execute()) {
            if (r.code() != 200 || r.body() == null || r.body().source().request(16385)) throw new IOException();
            String page = r.body().string();
            Matcher proof = Pattern.compile("[&]amp;proof=([0-9a-f]{64})\"").matcher(page);
            if (!proof.find()) throw new IOException();
            OwnerPairing.verify(origin, proof.group(1), token);
        }
        return new OwnerCore(origin, token, client);
    }
}
