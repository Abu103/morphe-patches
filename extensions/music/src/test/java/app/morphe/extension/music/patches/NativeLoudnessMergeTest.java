/*
 * Copyright 2026 Morphe.
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to Morphe contributions.
 */

package app.morphe.extension.music.patches;

// The merge lives in the shared library; these are the tests CI runs for it.

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertNull;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

import org.junit.Test;

import app.morphe.extension.shared.patches.NativeLoudnessMerge;

public class NativeLoudnessMergeTest {

    private static final long LOUDNESS_FIELD = 55405814;

    @Test
    public void graftsNativeMessageWhenSavedLacksTargetField() {
        final byte[] nativeMessage = concat(floatField(9, -14.0f), floatField(14, -7.0f));
        final byte[] weakMessage = floatField(9, -14.0f);
        final byte[] head = concat(tag(1, 0), varint(7));
        final byte[] tail = concat(tag(3, 0), varint(9));
        final byte[] saved = concat(head, lenDelim(LOUDNESS_FIELD, weakMessage), tail);

        final byte[] merged = NativeLoudnessMerge.mergeNativeLoudness(saved, nativeMessage);

        assertArrayEquals(concat(head, lenDelim(LOUDNESS_FIELD, nativeMessage), tail), merged);
    }

    @Test
    public void returnsInputOnNull() {
        final byte[] nativeMessage = concat(floatField(9, -14.0f), floatField(14, -7.0f));
        assertNull(NativeLoudnessMerge.mergeNativeLoudness(null, nativeMessage));

        final byte[] saved = concat(tag(1, 0), varint(7));
        assertArrayEquals(saved, NativeLoudnessMerge.mergeNativeLoudness(saved, null));
    }

    @Test
    public void returnsInputOnMalformedBytes() {
        final byte[] nativeMessage = concat(floatField(9, -14.0f), floatField(14, -7.0f));

        final byte[] truncatedTag = {(byte) 0x80};
        assertArrayEquals(truncatedTag, NativeLoudnessMerge.mergeNativeLoudness(truncatedTag, nativeMessage));

        final byte[] lengthOverrun = concat(tag(LOUDNESS_FIELD, 2), varint(9999), new byte[4]);
        assertArrayEquals(lengthOverrun, NativeLoudnessMerge.mergeNativeLoudness(lengthOverrun, nativeMessage));

        final byte[] truncatedMessage = concat(tag(LOUDNESS_FIELD, 2), varint(4), new byte[2]);
        assertArrayEquals(truncatedMessage,
                NativeLoudnessMerge.mergeNativeLoudness(truncatedMessage, nativeMessage));
    }

    @Test
    public void returnsInputWhenSavedAlreadyHasTargetField() {
        final byte[] strongMessage = concat(floatField(9, -14.0f), floatField(14, -7.0f));
        final byte[] head = concat(tag(1, 0), varint(7));
        final byte[] tail = concat(tag(3, 0), varint(9));
        final byte[] saved = concat(head, lenDelim(LOUDNESS_FIELD, strongMessage), tail);
        final byte[] otherNative = floatField(10, 1.0f);

        assertArrayEquals(saved, NativeLoudnessMerge.mergeNativeLoudness(saved, otherNative));
    }

    private static byte[] varint(long value) {
        final ByteArrayOutputStream out = new ByteArrayOutputStream();
        while (true) {
            final int b = (int) (value & 0x7F);
            value >>>= 7;
            if (value == 0) {
                out.write(b);
                break;
            }
            out.write(b | 0x80);
        }
        return out.toByteArray();
    }

    private static byte[] tag(long field, int wire) {
        return varint((field << 3) | wire);
    }

    private static byte[] lenDelim(long field, byte[] value) {
        return concat(tag(field, 2), varint(value.length), value);
    }

    private static byte[] floatField(long field, float value) {
        return concat(tag(field, 5),
                ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putFloat(value).array());
    }

    private static byte[] concat(byte[]... parts) {
        final ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (final byte[] part : parts) {
            out.write(part, 0, part.length);
        }
        return out.toByteArray();
    }
}
