/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.patches.youtube.layout.player.description

import app.morphe.patcher.extensions.InstructionExtensions.addInstructions
import app.morphe.patcher.extensions.InstructionExtensions.getInstruction
import app.morphe.patcher.extensions.InstructionExtensions.removeInstruction
import app.morphe.patcher.patch.patch
import app.morphe.patches.youtube.shared.Constants.COMPATIBILITY_YOUTUBE
import app.morphe.util.indexOfFirstInstructionOrThrow
import com.android.tools.smali.dexlib2.Opcode
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction
import com.android.tools.smali.dexlib2.iface.instruction.TwoRegisterInstruction

val expandVideoDescriptionsPatch = patch(
    name = "Expand video descriptions",
    description = "Shows the full video description when the description is opened, " +
            "without the See more step."
) {
    compatibleWith(COMPATIBILITY_YOUTUBE)

    execute {
        VideoDescriptionBodyStateFingerprint.let { fingerprint ->
            fingerprint.method.apply {
                // The command sets the description body state to collapsed, and the panel
                // then shows the description truncated with a See more button. The value
                // is the first boolean written after the state of the command is named.
                val stateIndex = fingerprint.instructionMatches.first().index
                val valueIndex = indexOfFirstInstructionOrThrow(stateIndex, Opcode.IPUT_BOOLEAN)
                val valueField = getInstruction<ReferenceInstruction>(valueIndex).reference
                val stateRegister = getInstruction<TwoRegisterInstruction>(valueIndex).registerB

                addInstructions(
                    valueIndex,
                    """
                        const/4 t0, 0x1
                        iput-boolean t0, v$stateRegister, $valueField
                    """
                )
                removeInstruction(valueIndex + 2)
            }
        }
    }
}