package com.aaron.jarvisvoice;

import org.junit.Test;
import static org.junit.Assert.*;

public class BasketReviewTest {
    @Test public void readPoundsAndTimeWithoutRecomputingRetailerTotal() {
        BasketReview result = BasketReview.read("2 x Milk £3.00\r\nBread\n£1.90\n"
                + "Savings -£0.30\nDelivery £2.00\nTotal: £6.60\n15 January 2030 11am to 12pm");
        assertEquals("£6.60", result.totalLabel());
        assertEquals(5, result.rows.size());
        assertEquals("Bread  ·  £1.90", result.rows.get(1));
        assertEquals("Savings  ·  -£0.30", result.rows.get(2));
        assertEquals(11, result.slot.start.getHour());
        assertFalse(result.skipped);
    }

    @Test public void totalsNeedExplicitAgreement() {
        assertEquals("No clear total", BasketReview.read("Subtotal £10\nDelivery £3.00").totalLabel());
        assertEquals("Totals disagree", BasketReview.read("Order total £3.00\nTotal due £4.00").totalLabel());
        assertEquals("£5.00", BasketReview.read("Total\n£5.00\nTotal £5").totalLabel());
        assertEquals("£4.30", BasketReview.read("Guide price\u00a0£4.30").totalLabel());
    }

    @Test public void rejectMisleadingAndOversizeLines() {
        for (String s : new String[]{"", "£1.00", "Total £1.999", "Unit £1.00 per pack £2.00",
                "https://example.test £2.50", "Card 0000 £20.00", "Total £1.2", "Item £3.99 per kg",
                "£3.00\n", "a".repeat(8192) + "\nTotal £3.20", "A\u202eB £1.00"}) {
            assertNull(BasketReview.read(s));
        }
        BasketReview limited = BasketReview.read("Milk £3.50\n".repeat(105));
        assertEquals(100, limited.rows.size());
        assertTrue(limited.skipped);
    }

    @Test public void conflictingDatesCannotPrefillACalendar() {
        var value = BasketReview.read("Total £4.00\nOrdered 01/02/2030\nDelivery 03/02/2030 10:00-11:00");
        assertNull(value.slot);
        assertEquals("£4.00",value.totalLabel());
    }
}
