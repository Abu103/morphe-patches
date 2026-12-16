/*
 * Copyright 2026 Morphe.
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to Morphe contributions.
 */

package app.morphe.extension.shared.patches;

import androidx.annotation.Nullable;

/**
 * Temporary helper for issue #6310. Stub for the red proof, the graft follows.
 */
public final class NativeLoudnessMerge {

    private NativeLoudnessMerge() {
    }

    @Nullable
    public static byte[] mergeNativeLoudness(@Nullable byte[] savedConfig, @Nullable byte[] nativeMessage) {
        return savedConfig;
    }
}
