package com.aaron.jarvisvoice;

import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.ResolverStyle;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only a date and time window cross into the review UI. No receipt storage or mailbox access. */
final class DeliverySlot {
    private static final Pattern DATE = Pattern.compile(
            "(?<![0-9])(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}"
            + "|[0-9]{1,2}(?:st|nd|rd|th)? [a-z]{3,9} [0-9]{4})(?![0-9])",
            Pattern.CASE_INSENSITIVE);
    private static final String TIME = "([0-9]{1,2}(?::[0-9]{2})? *(?:am|pm)?)";
    private static final Pattern WINDOW = Pattern.compile("(?<![0-9:])" + TIME
            + " *(?:-|–|—|to) *" + TIME + "(?![0-9:])", Pattern.CASE_INSENSITIVE);
    final ZonedDateTime start;
    final ZonedDateTime end;

    DeliverySlot(LocalDate day, LocalTime from, LocalTime to) {
        start = OwnerActivity.londonTime(day.atTime(from));
        end = OwnerActivity.londonTime(day.atTime(to));
        if (!end.isAfter(start)) throw new IllegalArgumentException();
    }

    private static LocalTime clock(String raw) {
        String value = raw.trim().replace(" ", "").toUpperCase(Locale.UK);
        if (!value.contains(":") && !value.endsWith("M")) throw new IllegalArgumentException();
        String pattern = value.endsWith("M") ? "h[:mm]a" : "H:mm";
        return LocalTime.parse(value, DateTimeFormatter.ofPattern(pattern, Locale.US)
                .withResolverStyle(ResolverStyle.STRICT));
    }

    static DeliverySlot read(String raw) {
        if (raw == null || raw.length() > 8192) return null;
        String text = raw.replaceAll("[\\s\\u00a0]+", " ");
        Matcher date = DATE.matcher(text);
        if (!date.find()) return null;
        String value = date.group().replaceFirst("(?i)(?<=\\d)(st|nd|rd|th) ", " ");
        if (date.find()) return null;
        Matcher hours = WINDOW.matcher(DATE.matcher(text).replaceAll(" "));
        if (!hours.find()) return null;
        String from = hours.group(1), to = hours.group(2);
        if (hours.find() || from.toUpperCase(Locale.UK).contains("M") != to.toUpperCase(Locale.UK).contains("M")) return null;
        for (String pattern : new String[]{"uuuu-MM-dd", "d/M/uuuu", "d MMMM uuuu", "d MMM uuuu"}) {
            try {
                LocalDate day = LocalDate.parse(value, new java.time.format.DateTimeFormatterBuilder()
                        .parseCaseInsensitive().appendPattern(pattern).toFormatter(Locale.UK)
                        .withResolverStyle(ResolverStyle.STRICT));
                if (day.getYear() < 2000 || day.getYear() > 2100) continue;
                return new DeliverySlot(day, clock(from), clock(to));
            } catch (java.time.DateTimeException | IllegalArgumentException invalid) {
                // Reject invalid or ambiguous UK times instead of adjusting a delivery.
            }
        }
        return null;
    }
}
