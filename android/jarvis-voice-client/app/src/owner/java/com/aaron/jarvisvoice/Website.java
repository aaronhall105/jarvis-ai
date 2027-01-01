package com.aaron.jarvisvoice;

import org.json.JSONArray;
import org.json.JSONObject;
import okhttp3.HttpUrl;

/** The vault stores a destination, never a login request or a browser session. */
final class Website {
    static final String TESCO = "https://www.tesco.com/";
    static final String AMAZON = "https://www.amazon.co.uk/";

    private Website() {}

    static String legacyLink(JSONObject entry) {
        if (entry.has("link")) return entry.optString("link");
        String site = entry.optString("site").trim();
        if (site.equalsIgnoreCase("Tesco")) return TESCO;
        if (site.equalsIgnoreCase("Amazon UK")) return AMAZON;
        try { return link(site); }
        catch (IllegalArgumentException ignored) { return ""; }
    }

    static String link(String input) {
        String s = input.trim();
        if (s.isEmpty() || s.length() > 1024 || s.startsWith("/")
                || s.matches("(?s).*[\\s\\p{Cntrl}\\\\@?#].*")) throw new IllegalArgumentException();
        if (!s.contains("://")) s = "https://" + s;
        HttpUrl u = HttpUrl.parse(s);
        if (u == null || !u.isHttps() || u.port() != 443 || !u.username().isEmpty()
                || !u.password().isEmpty() || !u.host().contains(".") || u.host().endsWith(".")
                || u.host().matches("[0-9.]+")) throw new IllegalArgumentException();
        return u.toString();
    }

    static String title(String address) {
        String host = HttpUrl.get(link(address)).host();
        if (host.equals("www.tesco.com") || host.equals("tesco.com")) return "Tesco";
        if (host.equals("www.amazon.co.uk") || host.equals("amazon.co.uk")) return "Amazon UK";
        return host;
    }

    static void put(JSONArray entries, int index, String address, String user, String password)
            throws Exception {
        String url = link(address);
        String login = user.trim();
        if (login.isEmpty() || password.isEmpty()) throw new IllegalArgumentException();
        for (int i = 0; i < entries.length(); i++) {
            JSONObject old = entries.getJSONObject(i);
            if (i != index && url.equals(legacyLink(old)) && login.equals(old.optString("user"))) {
                throw new IllegalArgumentException("duplicate");
            }
        }
        JSONObject value = new JSONObject().put("link", url).put("site", title(url))
                .put("user", login).put("password", password);
        entries.put(index < 0 ? entries.length() : index, value);
    }
}
