/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * Original implementation. The idea of showing the user a taste screen is inspired by
 * Flow (https://github.com/Flow-Tube/Flow), no Flow code is used.
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to Morphe contributions.
 */

package app.morphe.extension.youtube.learning;

/**
 * Counts of how videos were watched in one part of the week. Plain numbers with no words or titles.
 * Has no Android dependencies so it can be unit tested.
 */
final class WatchTally {

    /** Video length classes, in minutes: under 5, 5-15, 15-30, 30-60, over 60. */
    static final int LENGTH_CLASSES = 5;
    private static final long[] LENGTH_LIMITS_MS = {5 * 60_000L, 15 * 60_000L, 30 * 60_000L, 60 * 60_000L};
    /** A video watched at least this much counts as one the user was engaged with. */
    static final double ENGAGED_FRACTION = 0.30;
    static final double FINISHED_FRACTION = 0.90;

    private static final int FIELDS = 5 + 2 * LENGTH_CLASSES;

    long videos;
    long skipped;
    long finished;
    /** Sum of the watched fraction of every video, in thousandths. */
    long fractionMilli;
    long watchedMs;
    final long[] lengthAll = new long[LENGTH_CLASSES];
    final long[] lengthEngaged = new long[LENGTH_CLASSES];

    static int lengthClass(long lengthMs) {
        for (int i = 0; i < LENGTH_LIMITS_MS.length; i++) {
            if (lengthMs < LENGTH_LIMITS_MS[i]) return i;
        }
        return LENGTH_CLASSES - 1;
    }

    /**
     * Records one watched video. Videos without a usable watch fraction are ignored.
     */
    void record(long watchedMs, long lengthMs) {
        if (lengthMs < LearningEngine.MIN_VIDEO_LENGTH_MS || watchedMs < 0) {
            return;
        }
        final double fraction = Math.min(1.0, (double) watchedMs / lengthMs);
        videos++;
        if (LearningEngine.signalForWatch(watchedMs, lengthMs) == LearningEngine.SKIP_SIGNAL) skipped++;
        if (fraction >= FINISHED_FRACTION) finished++;
        fractionMilli += Math.round(fraction * 1000);
        this.watchedMs += Math.min(watchedMs, lengthMs);
        final int length = lengthClass(lengthMs);
        lengthAll[length]++;
        if (fraction >= ENGAGED_FRACTION) lengthEngaged[length]++;
    }

    void add(WatchTally other) {
        videos += other.videos;
        skipped += other.skipped;
        finished += other.finished;
        fractionMilli += other.fractionMilli;
        watchedMs += other.watchedMs;
        for (int i = 0; i < LENGTH_CLASSES; i++) {
            lengthAll[i] += other.lengthAll[i];
            lengthEngaged[i] += other.lengthEngaged[i];
        }
    }

    void reset() {
        videos = skipped = finished = fractionMilli = watchedMs = 0;
        java.util.Arrays.fill(lengthAll, 0);
        java.util.Arrays.fill(lengthEngaged, 0);
    }

    boolean isEmpty() {
        return videos == 0;
    }

    String serialize() {
        final StringBuilder sb = new StringBuilder(80);
        sb.append(videos).append(',').append(skipped).append(',').append(finished).append(',')
                .append(fractionMilli).append(',').append(watchedMs);
        for (long v : lengthAll) sb.append(',').append(v);
        for (long v : lengthEngaged) sb.append(',').append(v);
        return sb.toString();
    }

    /**
     * @return False if the text is not a tally. The tally is unchanged in that case.
     */
    boolean deserialize(String text) {
        final String[] parts = text.split(",");
        if (parts.length != FIELDS) {
            return false;
        }
        try {
            final long[] v = new long[FIELDS];
            for (int i = 0; i < FIELDS; i++) {
                v[i] = Long.parseLong(parts[i]);
                if (v[i] < 0) return false;
            }
            videos = v[0];
            skipped = v[1];
            finished = v[2];
            fractionMilli = v[3];
            watchedMs = v[4];
            for (int i = 0; i < LENGTH_CLASSES; i++) {
                lengthAll[i] = v[5 + i];
                lengthEngaged[i] = v[5 + LENGTH_CLASSES + i];
            }
            return true;
        } catch (NumberFormatException ex) {
            return false;
        }
    }
}
