package com.aaron.jarvisvoice;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Local preview of untrusted, owner-selected text. Never an order, quote or receipt. */
final class BasketReview {
    static final int LIMIT = 8192;
    private static final int MAX_ROWS = 100;
    private static final Pattern PRICE = Pattern.compile("^(.*?)\\s*([+-]?)\\s*£\\s*([0-9]{1,5}(?:\\.[0-9]{2})?)$");
    private static final Pattern TOTAL = Pattern.compile(
            "(?:(?:estimated|guide|grand|basket|trolley|order|shopping|final) )?total(?: price| to pay| due)?|amount due|guide price");
    private static final Pattern PRIVATE = Pattern.compile(
            ".*(?:@|https?://|www\\.|[0-9]{8}|\\b(?:password|address|card|email|telephone|phone|account|reference|token|payment)\\b).*");
    final List<String> rows = new ArrayList<>();
    final DeliverySlot slot;
    private Long total;
    private boolean ambiguous;
    boolean skipped;

    private BasketReview(DeliverySlot slot) {
        this.slot = slot;
    }

    String totalLabel() {
        if (ambiguous) return "Totals disagree";
        return total == null ? "No clear total" : "£" + ShoppingEstimate.pounds(total);
    }

    static BasketReview read(String input) {
        if (input == null || input.length() > LIMIT || input.indexOf('£') < 0) return null;
        BasketReview review = new BasketReview(DeliverySlot.read(input));
        String previous = "";
        for (String raw : input.split("\\r\\n?|\\n")) {
            String line = raw.replace('\u00a0', ' ').trim();
            if (line.length() > 180 || line.matches(".*[\\p{Cf}\\p{Cc}&&[^\\t]].*")) {
                review.skipped = true;
                previous = "";
                continue;
            }
            line = line.replaceAll("[ \\t]+", " ");
            if (!line.contains("£")) {
                previous = line;
                continue;
            }
            Matcher amount = PRICE.matcher(line);
            if (line.indexOf('£') != line.lastIndexOf('£') || !amount.matches()) {
                review.skipped = true;
                previous = "";
                continue;
            }
            String label = amount.group(1).isEmpty() ? previous : amount.group(1);
            previous = "";
            label = label.replaceFirst("[: ]+$", "");
            String name = label.toLowerCase(Locale.UK);
            if (label.isBlank() || label.length() > 100 || PRIVATE.matcher(name).matches()
                    || label.endsWith("-") || label.endsWith("−") || review.rows.size() >= MAX_ROWS) {
                review.skipped = true;
                continue;
            }
            long value = ShoppingEstimate.pence(amount.group(3));
            String sign = amount.group(2);
            if (TOTAL.matcher(name).matches() && sign.isEmpty()) {
                if (review.total != null && review.total != value) review.ambiguous = true;
                review.total = value;
            }
            review.rows.add(label + "  ·  " + sign + "£" + ShoppingEstimate.pounds(value));
        }
        return review.rows.isEmpty() ? null : review;
    }
}
