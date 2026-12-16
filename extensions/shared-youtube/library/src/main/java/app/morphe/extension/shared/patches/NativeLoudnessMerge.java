/*
 * Copyright 2026 Morphe.
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to Morphe contributions.
 */

package app.morphe.extension.shared.patches;

import androidx.annotation.Nullable;

/**
 * Temporary helper for issue #6310.
 * <p>
 * Grafts the loudness message of the native (online playback) player config into the player
 * config of a saved download, by wire bytes only, so it also works on raw saved bytes without
 * proto classes. The loudness message is field 55405814 of a player config; the music target
 * lives in field 14 inside that message. A saved config that already carries a message with
 * field 14 is left alone, and malformed bytes are returned unchanged. The caller seam wraps
 * this in its own try/catch (see BaseInAppDownloadsPatch where the config is chosen).
 */
public final class NativeLoudnessMerge {

    /** Field number of the loudness message inside a player config. */
    private static final long LOUDNESS_FIELD = 55405814;

    /** Length-delimited wire tag of {@link #LOUDNESS_FIELD}. */
    private static final long LOUDNESS_TAG = (LOUDNESS_FIELD << 3) | 2;

    /** Field number inside the loudness message that carries the music target. */
    private static final long TARGET_FIELD = 14;

    private NativeLoudnessMerge() {
    }

    /**
     * @param savedConfig   The player config bytes of a saved download, or null.
     * @param nativeMessage The loudness message bytes of the native config, or null.
     * @return The saved config with the native loudness message grafted in, or the input
     *         unchanged when either side is null or empty, the bytes are malformed, or the
     *         saved config already carries a loudness message with the target field.
     */
    @Nullable
    public static byte[] mergeNativeLoudness(@Nullable byte[] savedConfig, @Nullable byte[] nativeMessage) {
        try {
            if (savedConfig == null || nativeMessage == null
                    || savedConfig.length == 0 || nativeMessage.length == 0) {
                return savedConfig;
            }
            int index = 0;
            int loudnessFieldStart = -1;
            int loudnessValueStart = -1;
            int loudnessValueEnd = -1;
            while (index < savedConfig.length) {
                long[] tag = readVarint(savedConfig, index);
                if (tag == null) {
                    return savedConfig;
                }
                final long field = tag[0] >>> 3;
                final int wire = (int) (tag[0] & 7);
                final int valueEnd = valueEnd(savedConfig, (int) tag[1], wire);
                if (valueEnd < 0) {
                    return savedConfig;
                }
                if (field == LOUDNESS_FIELD && wire == 2) {
                    final long[] length = readVarint(savedConfig, (int) tag[1]);
                    if (length == null) {
                        return savedConfig;
                    }
                    loudnessFieldStart = index;
                    loudnessValueStart = (int) length[1];
                    loudnessValueEnd = valueEnd;
                }
                index = valueEnd;
            }
            if (loudnessFieldStart < 0) {
                // No loudness message yet, append the native one.
                final int length = savedConfig.length
                        + varintLength(LOUDNESS_TAG) + varintLength(nativeMessage.length) + nativeMessage.length;
                final byte[] merged = new byte[length];
                System.arraycopy(savedConfig, 0, merged, 0, savedConfig.length);
                int cursor = writeVarint(merged, savedConfig.length, LOUDNESS_TAG);
                cursor = writeVarint(merged, cursor, nativeMessage.length);
                System.arraycopy(nativeMessage, 0, merged, cursor, nativeMessage.length);
                return merged;
            }
            if (hasTargetField(savedConfig, loudnessValueStart, loudnessValueEnd)) {
                return savedConfig;
            }
            // Replace the message without the target field with the native one, tag included.
            final int head = loudnessFieldStart;
            final int tailLength = savedConfig.length - loudnessValueEnd;
            final int length = head + varintLength(LOUDNESS_TAG)
                    + varintLength(nativeMessage.length) + nativeMessage.length + tailLength;
            final byte[] merged = new byte[length];
            System.arraycopy(savedConfig, 0, merged, 0, head);
            int cursor = writeVarint(merged, head, LOUDNESS_TAG);
            cursor = writeVarint(merged, cursor, nativeMessage.length);
            System.arraycopy(nativeMessage, 0, merged, cursor, nativeMessage.length);
            System.arraycopy(savedConfig, loudnessValueEnd, merged,
                    cursor + nativeMessage.length, tailLength);
            return merged;
        } catch (Throwable ignored) {
            // The merge never throws, a failure keeps the saved config as it is.
            return savedConfig;
        }
    }

    /**
     * @return The end index of the field value with the given wire type, or -1 if it is
     *         malformed or runs past the array.
     */
    private static int valueEnd(byte[] bytes, int cursor, int wire) {
        switch (wire) {
            case 0: {
                final long[] value = readVarint(bytes, cursor);
                return value == null ? -1 : (int) value[1];
            }
            case 1:
                return cursor + 8 <= bytes.length ? cursor + 8 : -1;
            case 2: {
                final long[] length = readVarint(bytes, cursor);
                if (length == null) {
                    return -1;
                }
                final long end = length[1] + length[0];
                return end >= length[1] && end <= bytes.length ? (int) end : -1;
            }
            case 5:
                return cursor + 4 <= bytes.length ? cursor + 4 : -1;
            default:
                return -1;
        }
    }

    /**
     * @return Whether the message bytes carry the target field, false when malformed.
     */
    private static boolean hasTargetField(byte[] bytes, int start, int end) {
        int index = start;
        while (index < end) {
            final long[] tag = readVarint(bytes, index);
            if (tag == null || tag[1] > end) {
                return false;
            }
            final long field = tag[0] >>> 3;
            final int valueEnd = valueEnd(bytes, (int) tag[1], (int) (tag[0] & 7));
            if (valueEnd < 0 || valueEnd > end) {
                return false;
            }
            if (field == TARGET_FIELD) {
                return true;
            }
            index = valueEnd;
        }
        return false;
    }

    /**
     * @return The varint value and the index after it, or null when malformed.
     */
    @Nullable
    private static long[] readVarint(byte[] bytes, int index) {
        long value = 0;
        int shift = 0;
        int cursor = index;
        while (true) {
            if (cursor >= bytes.length || cursor - index >= 10) {
                return null;
            }
            final int b = bytes[cursor++] & 0xFF;
            value |= (long) (b & 0x7F) << shift;
            if ((b & 0x80) == 0) {
                return new long[]{value, cursor};
            }
            shift += 7;
        }
    }

    private static int writeVarint(byte[] bytes, int index, long value) {
        while (true) {
            final int b = (int) (value & 0x7F);
            value >>>= 7;
            if (value == 0) {
                bytes[index] = (byte) b;
                return index + 1;
            }
            bytes[index] = (byte) (b | 0x80);
            index++;
        }
    }

    private static int varintLength(long value) {
        int length = 1;
        while ((value >>>= 7) != 0) {
            length++;
        }
        return length;
    }
}
