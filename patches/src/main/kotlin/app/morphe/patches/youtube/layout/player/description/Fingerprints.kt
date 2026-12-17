/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.patches.youtube.layout.player.description

import app.morphe.patcher.Fingerprint
import app.morphe.patcher.string

/**
 * Command that opens the video description panel, which first resets the state that
 * decides whether the description body is expanded.
 */
internal object VideoDescriptionBodyStateFingerprint : Fingerprint(
    filters = listOf(
        string("structured-description-body-state-id")
    )
)