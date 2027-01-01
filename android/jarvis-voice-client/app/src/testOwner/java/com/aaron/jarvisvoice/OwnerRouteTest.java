package com.aaron.jarvisvoice;

import org.junit.Test;
import java.io.IOException;
import java.net.InetAddress;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Locale;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import okhttp3.OkHttpClient;
import static org.junit.Assert.*;

public class OwnerRouteTest {
    static final String URL = "https://core.example.ts.net:18811";
    static final String KEY = "synthetic".repeat(6);

    @Test public void hintsOnlyExtractThePrivateHost() {
        assertEquals(URL, OwnerDiscovery.hint("https://core.example.ts.net:443/irrelevant"));
        for (String bad : new String[]{"", "http://core.example.ts.net", "https://test.example",
                "https://user@core.example.ts.net/", "https://core.example.ts.net.invalid/"}) {
            assertEquals("", OwnerDiscovery.hint(bad));
        }
    }

    @Test public void acceptsOnlyExpectedAddressRanges() throws Exception {
        for (String ip : new String[]{"127.0.0.1","169.254.1.1","100.128.0.1","100.63.0.1",
                "0.0.0.0","10.0.0.2","example.org","100.76.01.4","100.92.270.5"}) {
            assertThrows(IOException.class, () -> OwnerRoute.away(URL, ip));
        }
        assertThrows(IOException.class, () -> OwnerRoute.privateIp("100.76.0.1",true));
        assertThrows(IOException.class, () -> OwnerRoute.away(URL+"/other","100.76.0.1"));
        assertThrows(IOException.class, () -> OwnerRoute.away("http://core.example.ts.net:18811","100.76.0.1"));
    }

    @Test public void singleHostAndNoProxyOrRedirect() throws Exception {
        OwnerRoute r = OwnerRoute.away(URL, "100.76.0.1");
        OkHttpClient c = r.client(new OkHttpClient.Builder());
        assertEquals(r.address,c.dns().lookup("core.example.ts.net").get(0));
        assertThrows(java.net.UnknownHostException.class, () -> c.dns().lookup("wrong.example"));
        assertFalse(c.followRedirects());
        assertFalse(c.retryOnConnectionFailure());
        assertEquals(java.net.Proxy.NO_PROXY, c.proxy());
    }

    @Test public void checksVpnAnswerAndQuestion() throws Exception {
        byte[] query = OwnerRoute.question("core.example.ts.net");
        byte[] reply = Arrays.copyOf(query,query.length+16);
        reply[2] = (byte)0x81;
        reply[7] = 1;
        ByteBuffer buffer = ByteBuffer.wrap(reply);
        buffer.position(query.length);
        buffer.putShort((short)0xc00c)
                .putShort((short)1).putShort((short)1).putInt(10).putShort((short)4)
                .put(new byte[]{100,75,2,1});
        assertEquals("100.75.2.1", OwnerRoute.answer(query, reply));
        for (int pos : new int[]{0,3,7,13,query.length+3,query.length+11,query.length+12}) {
            byte[] changed = reply.clone();
            changed[pos] ^= 1;
            assertThrows(IOException.class, () -> OwnerRoute.answer(query, changed));
        }
        assertThrows(IOException.class, () -> OwnerRoute.answer(query, query));
    }

    private static byte[] sign(byte[] key,String value) throws Exception {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key,"HmacSHA256"));
        return m.doFinal(value.getBytes(StandardCharsets.US_ASCII));
    }

    @Test public void homeReplyBoundToChallengeAddressAndCredential() throws Exception {
        OwnerRoute.Probe probe=new OwnerRoute.Probe(KEY);
        String req=new String(probe.packet(),StandardCharsets.US_ASCII);
        assertFalse(req.contains(KEY));
        String body=req.substring(0,req.lastIndexOf(' '))+" "+URL+" 192.168.20.3 100.76.0.1";
        StringBuilder response=new StringBuilder(body+" ");
        for(byte b:sign(sign(KEY.getBytes(StandardCharsets.UTF_8),"jarvis-owner-discovery-v1"),body))
            response.append(String.format(Locale.ROOT,"%02x",b&255));
        InetAddress sender=InetAddress.getByName("192.168.20.3");
        String msg=response.toString();
        OwnerRoute result=probe.decode(msg,sender);
        assertTrue(result.home);
        assertEquals(result.origin,URL);
        assertEquals(result.remote,"100.76.0.1");
        assertThrows(IOException.class, () -> probe.decode(msg.replace("core.", "other."),sender));
        assertThrows(IOException.class, () -> probe.decode(msg,InetAddress.getByName("192.168.20.4")));
        assertThrows(IOException.class, () -> new OwnerRoute.Probe(KEY).decode(msg,sender));
        assertThrows(IllegalArgumentException.class, () -> new OwnerRoute.Probe(""));
    }
}
