package com.aaron.jarvisvoice;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

/** Optional, owner-entered line totals in pence. No implicit price or cart mutation. */
final class ShoppingEstimate {
    private ShoppingEstimate() {}

    static long pence(String raw) {
        String value = raw.trim().replaceFirst("^£ *", "");
        if (!value.matches("[0-9]{1,5}(?:[.][0-9]{1,2})?")) throw new IllegalArgumentException();
        return new BigDecimal(value).movePointRight(2).longValueExact();
    }

    static String pounds(long pence) {
        return BigDecimal.valueOf(pence, 2).setScale(2, RoundingMode.UNNECESSARY).toPlainString();
    }

    static String key(boolean tesco) {
        return tesco ? "tesco_estimate" : "amazon_estimate";
    }

    static JSONObject current(JSONObject vault, boolean tesco, JSONArray items) {
        JSONObject value = vault.optJSONObject(key(tesco));
        if (value == null || !items.toString().equals(value.optString("list"))) return null;
        return value;
    }

    static JSONObject calculate(JSONArray items, String[] lines, String delivery) throws Exception {
        if (items.length() != lines.length) throw new IllegalArgumentException();
        JSONArray prices = new JSONArray();
        long total = 0;
        int known = 0;
        for (String raw : lines) {
            if (raw.isBlank()) prices.put("");
            else {
                long price = pence(raw);
                prices.put(pounds(price));
                total += price;
                known++;
            }
        }
        boolean fee = !delivery.isBlank();
        long shipping = fee ? pence(delivery) : 0;
        String label = known == lines.length && fee ? "Estimated total" : "Known costs";
        return new JSONObject().put("list", items.toString()).put("prices", prices)
                .put("fee", fee ? pounds(shipping) : "")
                .put("summary", String.format(Locale.UK, "%s · £%s", label, pounds(total + shipping)))
                .put("coverage", known + " of " + lines.length + " priced · Delivery "
                        + (fee ? "£" + pounds(shipping) : "unknown"));
    }
}
