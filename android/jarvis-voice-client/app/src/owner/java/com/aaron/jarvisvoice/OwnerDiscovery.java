package com.aaron.jarvisvoice;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.SystemClock;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.function.BooleanSupplier;

import okhttp3.HttpUrl;
import okhttp3.OkHttpClient;

/** Foreground only. No scanning, global DNS changes or persistent background service. */
final class OwnerDiscovery {
    final OwnerCore core;
    final OwnerRoute route;

    private OwnerDiscovery(OwnerRoute route, Network network, String token) throws Exception {
        this.route = route;
        core = route.verify(route.client(new OkHttpClient.Builder()
                .socketFactory(network.getSocketFactory())), token);
    }

    static String hint(String value) {
        HttpUrl url = HttpUrl.parse(value);
        if (url == null || !url.isHttps() || !url.username().isEmpty() || !url.password().isEmpty()) return "";
        String origin = "https://" + url.host() + ":" + OwnerRoute.PORT;
        return OwnerRoute.supported(origin) ? origin : "";
    }

    private static boolean tailnet(LinkProperties props) {
        for (LinkAddress a : props.getLinkAddresses()) {
            try {
                OwnerRoute.privateIp(a.getAddress().getHostAddress(), false);
                return true;
            } catch (IOException ignored) { }
        }
        return false;
    }

    private static OwnerRoute local(Network wifi, LinkAddress link, SharedPreferences hints,
                                    String token) throws Exception {
        int bits = link.getPrefixLength();
        if (!(link.getAddress() instanceof Inet4Address) || !link.getAddress().isSiteLocalAddress()
                || bits < 16 || bits > 30) return null;
        int ip = ByteBuffer.wrap(link.getAddress().getAddress()).getInt();
        int mask = -1 << (32 - bits);
        InetAddress broadcast = InetAddress.getByAddress(ByteBuffer.allocate(4).putInt(ip | ~mask).array());
        try (DatagramSocket socket = new DatagramSocket()) {
            wifi.bindSocket(socket);
            socket.setBroadcast(true);
            String saved = hints.getString("home", "");
            for (int round = 0; round < 2; round++) {
                OwnerRoute.Probe probe = new OwnerRoute.Probe(token);
                byte[] bytes = probe.packet();
                InetAddress dest = broadcast;
                if (round == 0 && !saved.isEmpty()) {
                    InetAddress prior = OwnerRoute.privateIp(saved, true);
                    if ((ByteBuffer.wrap(prior.getAddress()).getInt() & mask) == (ip & mask)) dest = prior;
                }
                socket.send(new DatagramPacket(bytes, bytes.length, dest, OwnerRoute.PORT));
                long deadline = SystemClock.elapsedRealtime() + 400;
                for (int attempts = 0; attempts < 8; attempts++) {
                    long left = deadline - SystemClock.elapsedRealtime();
                    if (left <= 0) break;
                    socket.setSoTimeout((int) left);
                    DatagramPacket p = new DatagramPacket(new byte[512], 512);
                    try { socket.receive(p); } catch (java.net.SocketTimeoutException timeout) { break; }
                    if (p.getPort() != OwnerRoute.PORT || !(p.getAddress() instanceof Inet4Address)
                            || (ByteBuffer.wrap(p.getAddress().getAddress()).getInt() & mask) != (ip & mask)) continue;
                    try {
                        return probe.decode(new String(p.getData(), 0, p.getLength(), StandardCharsets.US_ASCII),
                                p.getAddress());
                    } catch (IOException ignored) { /* Ignore unrelated datagrams. */ }
                }
            }
        }
        return null;
    }

    static SharedPreferences hints(Context context) {
        return context.getSharedPreferences("owner_route_hints", Context.MODE_PRIVATE);
    }

    @SuppressWarnings("deprecation") // Need both underlying Wi-Fi and VPN during one foreground probe.
    static OwnerDiscovery connect(Context context, String trusted, String token, BooleanSupplier active) throws Exception {
        ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
        SharedPreferences cache = hints(context);
        Network vpn = null;
        for (Network network : cm.getAllNetworks()) {
            NetworkCapabilities cap = cm.getNetworkCapabilities(network);
            LinkProperties props = cm.getLinkProperties(network);
            if (cap == null || props == null || !active.getAsBoolean()) continue;
            if (cap.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                if (tailnet(props)) vpn = network;
            } else if (cap.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                for (LinkAddress link : props.getLinkAddresses()) {
                    try {
                        OwnerRoute route = local(network, link, cache, token);
                        if (route == null || !active.getAsBoolean()
                                || (!trusted.isEmpty() && !trusted.equals(route.origin))) continue;
                        return new OwnerDiscovery(route, network, token);
                    } catch (Exception unavailable) { /* Try private remote access. */ }
                }
            }
        }
        if (vpn == null || !active.getAsBoolean()) throw new IOException();
        Set<String> origins = new LinkedHashSet<>();
        if (!trusted.isEmpty()) origins.add(trusted);
        else {
            origins.add(hint(cache.getString("origin", "")));
            SharedPreferences old = context.getSharedPreferences("jarvis_voice_settings", Context.MODE_PRIVATE);
            // Older installations persisted the same server under several roles.
            // Use only a host name. No legacy credentials or developer endpoints.
            for (String key : new String[]{"remote_core_url_v190140", "last_good_core_url_v190340",
                    "core_url", "remote_developer_url_v190210", "developer_url_v190210"}) {
                origins.add(hint(old.getString(key, "")));
            }
        }
        origins.remove("");
        for (String origin : origins) {
            if (!active.getAsBoolean()) break;
            if (origin.equals(cache.getString("origin", ""))) {
                try {
                    return new OwnerDiscovery(OwnerRoute.away(origin, cache.getString("remote", "")), vpn, token);
                } catch (Exception stale) { /* Resolve again on this VPN only. */ }
            }
            try (DatagramSocket socket = new DatagramSocket()) {
                vpn.bindSocket(socket);
                String address = OwnerRoute.resolve(socket, OwnerCore.origin(origin).host());
                if (active.getAsBoolean()) return new OwnerDiscovery(OwnerRoute.away(origin, address), vpn, token);
            } catch (Exception unavailable) { /* Never send a token to an unverified host. */ }
        }
        throw new IOException();
    }

    void remember(Context context) {
        SharedPreferences.Editor editor = hints(context).edit()
                .putString("origin", route.origin).putString("remote", route.remote);
        if (route.home) editor.putString("home", route.address.getHostAddress());
        editor.apply();
    }
}
