/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.reddit.patches;

import static org.junit.Assert.assertEquals;

import org.junit.BeforeClass;
import org.junit.Test;

import app.morphe.extension.shared.TestEnvironment;

public class HideMediaViewerComponentsPatchTest {

    private static final long NOW_MS = 1_700_000_000_000L;

    @BeforeClass
    public static void bootstrap() {
        TestEnvironment.bootstrap();
    }

    @Test
    public void advancesPositionWhilePlaying() {
        long snapshot = NOW_MS - 5_000;
        assertEquals(15_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 1.0f, true, snapshot, NOW_MS));
    }

    @Test
    public void followsPlaybackSpeed() {
        long snapshot = NOW_MS - 5_000;
        assertEquals(20_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 2.0f, true, snapshot, NOW_MS));
    }

    @Test
    public void keepsPositionWhenNotPlaying() {
        long snapshot = NOW_MS - 5_000;
        assertEquals(10_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 1.0f, false, snapshot, NOW_MS));
    }

    @Test
    public void keepsPositionWithoutValidSnapshot() {
        assertEquals(10_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 1.0f, true, null, NOW_MS));
        assertEquals(10_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 1.0f, true, NOW_MS + 1, NOW_MS));
        assertEquals(10_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 1.0f, true, NOW_MS - 2 * 24 * 60 * 60 * 1000L, NOW_MS));
        assertEquals(10_000, HideMediaViewerComponentsPatch.computeSeekbarPosition(
                10_000, 0.0f, true, NOW_MS - 5_000, NOW_MS));
    }
}
