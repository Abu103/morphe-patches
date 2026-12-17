/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.music.shared;

import android.view.View;
import android.view.ViewGroup;
import android.view.ViewParent;

import androidx.annotation.Nullable;

import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;

import app.morphe.extension.shared.Logger;

/**
 * Turns off the clipping of the parents of a view that draws outside of them.
 * <p>
 * More than one view can turn off the clipping of the same parents. The clipping of a parent
 * is restored only once no view needs it off anymore.
 */
public final class ParentClipping {

    // 6035DBG temporary diagnostics for issue #6035 tablet reproduction. Remove before PR.
    private static String describe(ViewGroup group) {
        int id = group.getId();
        String name;
        if (id == View.NO_ID || id == 0) {
            name = "no-id";
        } else {
            try {
                name = group.getResources().getResourceEntryName(id);
            } catch (Exception ex) {
                name = "0x" + Integer.toHexString(id);
            }
        }
        return group.getClass().getSimpleName() + "#" + name + "@" + Integer.toHexString(System.identityHashCode(group));
    }

    private static String ownerName(Object owner) {
        return owner.getClass().getSimpleName() + "@" + Integer.toHexString(System.identityHashCode(owner));
    }

    private static String flags(ViewGroup group) {
        return "cc=" + (group.getClipChildren() ? 1 : 0)
                + " cp=" + (group.getClipToPadding() ? 1 : 0)
                + " co=" + (group.getClipToOutline() ? 1 : 0);
    }

    private record ClipState(boolean clipChildren, boolean clipToPadding, boolean clipToOutline) {
    }

    /**
     * Clipping of each parent before it was turned off.
     */
    private static final Map<ViewGroup, ClipState> originalStates = new IdentityHashMap<>();

    /**
     * Parents with clipping turned off, for each owner.
     */
    private static final Map<Object, List<ViewGroup>> ownerParents = new IdentityHashMap<>();

    private ParentClipping() {
    }

    /**
     * Turns off the clipping of the parents of the view, up to and including the last parent,
     * or up to the content view of the window if the last parent is null.
     * If the owner already turned it off, only turns it off again where it was turned on.
     *
     * @param owner Identifies the caller in {@link #restore(Object)}.
     */
    public static void disable(Object owner, View view, @Nullable ViewGroup lastParent) {
        List<ViewGroup> turnedOff = ownerParents.get(owner);
        if (turnedOff != null) {
            // Another patch can turn the clipping on again, such as the rounded artwork
            // of the glass miniplayer when the player opens.
            for (ViewGroup group : turnedOff) {
                boolean changed = false;
                if (group.getClipChildren()) { group.setClipChildren(false); changed = true; }
                if (group.getClipToPadding()) { group.setClipToPadding(false); changed = true; }
                if (group.getClipToOutline()) { group.setClipToOutline(false); changed = true; }
                if (changed) {
                    Logger.printInfo(() -> "6035DBG disable re-apply owner=" + ownerName(owner)
                            + " group=" + describe(group));
                }
            }
            return;
        }

        List<ViewGroup> parents = new ArrayList<>();
        for (ViewParent parent = view.getParent(); parent instanceof ViewGroup group;
             parent = group.getParent()) {
            if (group.getId() == android.R.id.content) break;

            final String before = flags(group);
            final boolean first = !originalStates.containsKey(group);
            if (first) {
                originalStates.put(group, new ClipState(group.getClipChildren(),
                        group.getClipToPadding(), group.getClipToOutline()));
            }
            group.setClipChildren(false);
            group.setClipToPadding(false);
            // The rounded player card clips to its outline even without clipChildren.
            group.setClipToOutline(false);
            parents.add(group);
            final ViewGroup theGroup = group;
            final String after = flags(group);
            final String lastParentName = lastParent == null ? "null" : describe(lastParent);
            Logger.printInfo(() -> "6035DBG disable owner=" + ownerName(owner)
                    + " group=" + describe(theGroup) + " first=" + first
                    + " before=[" + before + "] after=[" + after + "]"
                    + " lastParent=" + lastParentName);

            if (group == lastParent) break;
        }
        ownerParents.put(owner, parents);
        final int count = parents.size();
        Logger.printInfo(() -> "6035DBG disable owner=" + ownerName(owner)
                + " recorded groups=" + count);
    }

    /**
     * Restores the clipping that the owner turned off, of the parents no other owner needs.
     */
    public static void restore(Object owner) {
        List<ViewGroup> parents = ownerParents.remove(owner);
        if (parents == null) {
            Logger.printInfo(() -> "6035DBG restore owner=" + ownerName(owner) + " NO-ENTRY");
            return;
        }
        Logger.printInfo(() -> "6035DBG restore owner=" + ownerName(owner)
                + " groups=" + parents.size());

        for (ViewGroup group : parents) {
            if (isUsedByOtherOwner(group)) {
                Logger.printInfo(() -> "6035DBG restore owner=" + ownerName(owner)
                        + " SKIP-used-by-other group=" + describe(group));
                continue;
            }

            ClipState state = originalStates.remove(group);
            if (state == null) {
                Logger.printInfo(() -> "6035DBG restore owner=" + ownerName(owner)
                        + " SKIP-no-state group=" + describe(group));
                continue;
            }
            group.setClipChildren(state.clipChildren);
            group.setClipToPadding(state.clipToPadding);
            group.setClipToOutline(state.clipToOutline);
            Logger.printInfo(() -> "6035DBG restore owner=" + ownerName(owner)
                    + " restored group=" + describe(group) + " to=[cc="
                    + (state.clipChildren ? 1 : 0) + " cp=" + (state.clipToPadding ? 1 : 0)
                    + " co=" + (state.clipToOutline ? 1 : 0) + "] now=[" + flags(group) + "]");
        }
    }

    private static boolean isUsedByOtherOwner(ViewGroup group) {
        for (List<ViewGroup> parents : ownerParents.values()) {
            if (parents.contains(group)) return true;
        }
        return false;
    }
}
