/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.reddit.utils;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/**
 * The hand-read DataStore PreferenceMap parser. Corrupt or truncated files must
 * return null so the caller falls back to shared preferences, not throw.
 */
public class RedditAccountsTest {

    private static final String KEY = "active_session_name";
    private static final String VALUE = "com.reddit.auth_active.someuser";

    @Test
    public void readsStringValueForKey() {
        assertEquals(VALUE, RedditAccounts.readStringPreference(preferenceEntry(KEY, VALUE), KEY));
    }

    @Test
    public void findsValueInSecondEntry() {
        byte[] data = concat(
                preferenceEntry("other_key", "other_value"),
                preferenceEntry(KEY, VALUE));

        assertEquals(VALUE, RedditAccounts.readStringPreference(data, KEY));
    }

    @Test
    public void returnsNullForMissingKey() {
        assertNull(RedditAccounts.readStringPreference(preferenceEntry("other_key", "other_value"), KEY));
    }

    @Test
    public void returnsNullForTruncatedEntry() {
        byte[] entry = preferenceEntry(KEY, VALUE);
        byte[] truncated = Arrays.copyOf(entry, entry.length - 3);

        assertNull(RedditAccounts.readStringPreference(truncated, KEY));
    }

    @Test
    public void returnsNullForOversizedLength() {
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        writeVarint(data, (1 << 3) | 2);
        writeVarint(data, Integer.MAX_VALUE);
        data.write('a');
        data.write('b');
        data.write('c');

        assertNull(RedditAccounts.readStringPreference(data.toByteArray(), KEY));
    }

    @Test
    public void returnsNullForEmptyData() {
        assertNull(RedditAccounts.readStringPreference(new byte[0], KEY));
    }

    @Test
    public void returnsNullForLoneTagByte() {
        assertNull(RedditAccounts.readStringPreference(new byte[]{0x0A}, KEY));
    }

    @Test
    public void returnsNullForOversizedInnerFieldLength() {
        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        writeVarint(entry, (1 << 3) | 2);
        writeVarint(entry, Integer.MAX_VALUE);
        entry.write('a');
        entry.write('b');

        assertNull(RedditAccounts.readStringPreference(lengthDelimited(1, entry.toByteArray()), KEY));
    }

    @Test
    public void returnsNullForZeroLengthValueField() {
        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        byte[] keyField = lengthDelimited(1, KEY.getBytes(StandardCharsets.UTF_8));
        entry.write(keyField, 0, keyField.length);
        writeVarint(entry, (2 << 3) | 2);
        writeVarint(entry, 0);

        assertNull(RedditAccounts.readStringPreference(lengthDelimited(1, entry.toByteArray()), KEY));
    }

    @Test
    public void returnsNullWhenStringLengthExceedsItsField() {
        ByteArrayOutputStream valuePayload = new ByteArrayOutputStream();
        valuePayload.write((5 << 3) | 2);
        writeVarint(valuePayload, 100);
        valuePayload.write('a');
        valuePayload.write('b');
        byte[] valueField = lengthDelimited(2, valuePayload.toByteArray());
        byte[] paddingField = lengthDelimited(3, new byte[200]);
        byte[] keyField = lengthDelimited(1, KEY.getBytes(StandardCharsets.UTF_8));

        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        entry.write(keyField, 0, keyField.length);
        entry.write(valueField, 0, valueField.length);
        entry.write(paddingField, 0, paddingField.length);

        assertNull(RedditAccounts.readStringPreference(lengthDelimited(1, entry.toByteArray()), KEY));
    }

    @Test
    public void returnsNullForOverlongEntryTag() {
        // Entry content without its outer tag, preceded by an overlong tag varint.
        // The parser must not resynchronize onto the content and return its value.
        byte[] keyField = lengthDelimited(1, KEY.getBytes(StandardCharsets.UTF_8));
        byte[] stringField = lengthDelimited(5, VALUE.getBytes(StandardCharsets.UTF_8));
        byte[] valueField = lengthDelimited(2, stringField);

        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        entry.write(keyField, 0, keyField.length);
        entry.write(valueField, 0, valueField.length);

        ByteArrayOutputStream data = new ByteArrayOutputStream();
        for (int i = 0; i < 5; i++) {
            data.write(0x8A);
        }
        writeVarint(data, entry.size());
        byte[] entryBytes = entry.toByteArray();
        data.write(entryBytes, 0, entryBytes.length);

        assertNull(RedditAccounts.readStringPreference(data.toByteArray(), KEY));
    }

    @Test
    public void returnsNullForOverlongFieldTag() {
        // An overlong tag as the first field tag inside an entry, then a zero byte
        // and the valid fields. The parser must not resynchronize onto them.
        byte[] keyField = lengthDelimited(1, KEY.getBytes(StandardCharsets.UTF_8));
        byte[] stringField = lengthDelimited(5, VALUE.getBytes(StandardCharsets.UTF_8));
        byte[] valueField = lengthDelimited(2, stringField);

        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        for (int i = 0; i < 5; i++) {
            entry.write(0x8A);
        }
        entry.write(0);
        entry.write(keyField, 0, keyField.length);
        entry.write(valueField, 0, valueField.length);

        assertNull(RedditAccounts.readStringPreference(lengthDelimited(1, entry.toByteArray()), KEY));
    }

    private static byte[] preferenceEntry(String key, String value) {
        byte[] keyField = lengthDelimited(1, key.getBytes(StandardCharsets.UTF_8));
        byte[] stringField = lengthDelimited(5, value.getBytes(StandardCharsets.UTF_8));
        byte[] valueField = lengthDelimited(2, stringField);

        ByteArrayOutputStream entry = new ByteArrayOutputStream();
        entry.write(keyField, 0, keyField.length);
        entry.write(valueField, 0, valueField.length);
        return lengthDelimited(1, entry.toByteArray());
    }

    private static byte[] lengthDelimited(int fieldNumber, byte[] payload) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        writeVarint(out, (fieldNumber << 3) | 2);
        writeVarint(out, payload.length);
        out.write(payload, 0, payload.length);
        return out.toByteArray();
    }

    private static void writeVarint(ByteArrayOutputStream out, int value) {
        while (true) {
            if ((value & ~0x7F) == 0) {
                out.write(value);
                return;
            }
            out.write((value & 0x7F) | 0x80);
            value >>>= 7;
        }
    }

    private static byte[] concat(byte[] first, byte[] second) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(first, 0, first.length);
        out.write(second, 0, second.length);
        return out.toByteArray();
    }
}
