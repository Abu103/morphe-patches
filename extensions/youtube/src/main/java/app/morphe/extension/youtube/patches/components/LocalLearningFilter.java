/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to Morphe contributions.
 */

package app.morphe.extension.youtube.patches.components;

import androidx.annotation.Nullable;

import com.google.protobuf.InvalidProtocolBufferException;

import app.morphe.extension.shared.Logger;
import app.morphe.extension.shared.patches.components.BufferPhraseFilter;
import app.morphe.extension.shared.patches.components.ContextInterface;
import app.morphe.extension.shared.patches.components.StringFilterGroup;
import app.morphe.extension.youtube.innertube.ElementTexts.Element;
import app.morphe.extension.youtube.innertube.ElementTexts.ElementModel;
import app.morphe.extension.youtube.innertube.ElementTexts.LockupMetadataViewModel;
import app.morphe.extension.youtube.innertube.ElementTexts.MetadataPart;
import app.morphe.extension.youtube.innertube.ElementTexts.MetadataRow;
import app.morphe.extension.youtube.innertube.ElementTexts.VideoData;
import app.morphe.extension.youtube.innertube.ElementTexts.VideoMetadata;
import app.morphe.extension.youtube.innertube.ElementTexts.ViewModelHolder;
import app.morphe.extension.youtube.learning.LocalLearningAccess;
import app.morphe.extension.youtube.settings.Settings;
import app.morphe.extension.youtube.shared.NavigationBar;
import app.morphe.extension.youtube.shared.PlayerType;

/**
 * Hides home feed videos that closely match what the user repeatedly skipped.
 * Only videos are hidden. Shorts, shelves and other feed items are never touched.
 * <p>
 * Uses the same feed paths, element parsing and "everything was hidden" protection as
 * {@link KeywordContentFilter}.
 */
@SuppressWarnings("unused")
public final class LocalLearningFilter extends BufferPhraseFilter {

    private static final String HIDDEN_MATCH = "local learning";

    @Override
    protected void reparseIfNeeded() {
        // Nothing is parsed. The profile is read on demand.
    }

    @Override
    protected boolean isActiveForFeedContext(ContextInterface contextInterface) {
        if (!LocalLearningAccess.isHidingEnabled()) {
            return false;
        }
        // Must check player type first, as search bar can be active behind the player.
        if (PlayerType.getCurrent().isMaximizedOrFullscreen()) {
            return true; // Videos below the player are treated as the home feed.
        }
        if (NavigationBar.isSearchBarActive()) {
            return false; // Search results are never hidden.
        }
        NavigationBar.NavigationButton selected =
                NavigationBar.NavigationButton.getSelectedNavigationButton(contextInterface);
        return selected == null || selected == NavigationBar.NavigationButton.HOME;
    }

    @Nullable
    @Override
    protected String matchBuffer(byte[] buffer, CharSequence path, StringFilterGroup matchedGroup,
                                 ContextInterface contextInterface) {
        try {
            ElementModel model = KeywordContentFilter.findModel(Element.parseFrom(buffer));
            if (model == null) {
                return null;
            }

            final String layout;
            final String title;
            final String context;
            int contentType = -1;
            int collectionStack = -1;
            boolean hasThumbnail = false;
            if (model.hasVideoWithContextModel()) {
                layout = "classic";
                collectionStack = model.getVideoWithContextModel().getData().getCollectionStack();
                VideoData video = model.getVideoWithContextModel().getData().getVideoData();
                VideoMetadata metadata = video.getMetadata();
                LockupMetadataViewModel lockup = video.getLockupMetadata().getLockupMetadataViewModel();
                title = metadata.getTitle().isEmpty() ? lockup.getTitle().getContent() : metadata.getTitle();
                context = metadata.getByline() + ' ' + lockupText(lockup);
            } else if (model.hasCompactVideoMetadataModel()) {
                layout = "compact";
                title = model.getCompactVideoMetadataModel().getMetadata().getTitle();
                context = "";
            } else if (model.getYoutubeModel().getViewModel().hasLockupViewModel()) {
                layout = "lockup";
                ViewModelHolder viewModel = model.getYoutubeModel().getViewModel();
                contentType = viewModel.getLockupViewModel().getContentType();
                hasThumbnail = viewModel.getLockupViewModel().getContentImage().hasThumbnailViewModel();
                LockupMetadataViewModel lockup = viewModel.getLockupViewModel().getMetadata()
                        .getLockupMetadataViewModel();
                title = lockup.getTitle().getContent();
                context = lockupText(lockup);
            } else {
                layout = "other";
                title = "";
                context = "";
            }

            // DIAGNOSTIC, temporary. Never merged.
            final int diagType = contentType;
            final int diagStack = collectionStack;
            final boolean diagThumb = hasThumbnail;
            Logger.printDebug(() -> "LLDIAG layout=" + layout + " type=" + diagType + " stack=" + diagStack
                    + " thumb=" + diagThumb + " title=" + (title.length() > 40 ? title.substring(0, 40) : title));

            if (title.isEmpty()) {
                return null;
            }
            return LocalLearningAccess.shouldHide(title, context) ? HIDDEN_MATCH : null;
        } catch (IllegalArgumentException | InvalidProtocolBufferException ex) {
            Logger.printException(() -> "matchBuffer failure", ex);
            return null;
        }
    }

    private static String lockupText(LockupMetadataViewModel lockup) {
        StringBuilder text = new StringBuilder();
        for (MetadataRow row : lockup.getMetadata().getContentMetadataViewModel().getMetadataRowsList()) {
            for (MetadataPart part : row.getMetadataPartsList()) {
                text.append(part.getText().getContent()).append(' ');
            }
        }
        return text.toString();
    }
}
