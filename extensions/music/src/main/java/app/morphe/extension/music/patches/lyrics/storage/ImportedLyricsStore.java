/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches/pull/6183
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.music.patches.lyrics.storage;

import android.content.Context;
import android.net.Uri;

import androidx.annotation.Nullable;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

import app.morphe.extension.music.patches.lyrics.LyricsDirectories;
import app.morphe.extension.music.patches.lyrics.model.Lyrics;
import app.morphe.extension.music.patches.lyrics.parsers.TTMLParser;
import app.morphe.extension.shared.Logger;
import app.morphe.extension.shared.Utils;

/**
 * TTML files the user imported, one per video id. The file is kept as it was picked and parsed
 * again on every load, so parser fixes apply to files imported earlier.
 */
public final class ImportedLyricsStore {

    public static final String PROVIDER_NAME = "Local TTML";

    private static final String EXTENSION = ".ttml";

    private static final int MAX_TTML_BYTES = 10 * 1024 * 1024;

    private ImportedLyricsStore() {
    }

    /**
     * Reads and parses the file, and keeps it for the video id if it holds lyrics. Replaces a
     * file imported earlier for the same video id. Blocks on file IO.
     *
     * @return The parsed lyrics, or null if the file could not be read or has no lyrics.
     */
    @Nullable
    public static Lyrics importFile(String videoId, Uri uri) {
        Utils.verifyOffMainThread();
        Context context = Utils.getContext();
        if (context == null || videoId.isEmpty()) {
            return null;
        }

        File tempFile = null;
        try (InputStream in = context.getContentResolver().openInputStream(uri)) {
            if (in == null) {
                Logger.printInfo(() -> "Could not open the TTML file: " + uri);
                return null;
            }
            String ttml = readFully(in);
            Lyrics parsed = parse(ttml);
            if (parsed == null) {
                Logger.printInfo(() -> "The picked file has no TTML lyrics: " + uri);
                return null;
            }

            File file = fileFor(videoId);
            if (file == null) {
                Logger.printInfo(() -> "The imported lyrics directory is not available");
                return null;
            }
            // Write to a temp file and rename over the target, so a failure mid-write
            // cannot destroy lyrics imported earlier.
            // Unique per call, so overlapping imports for the same song cannot corrupt each other.
            tempFile = new File(file.getParentFile(), file.getName() + "." + System.nanoTime() + ".tmp");
            try (FileOutputStream out = new FileOutputStream(tempFile)) {
                out.write(ttml.getBytes(StandardCharsets.UTF_8));
            }
            if (!tempFile.renameTo(file)) {
                Utils.deleteQuietly(tempFile);
                Logger.printInfo(() -> "Could not save the imported TTML file: " + file);
                return null;
            }
            return parsed;
        } catch (Exception ex) {
            Logger.printException(() -> "importFile failure", ex);
            return null;
        } finally {
            if (tempFile != null) Utils.deleteQuietly(tempFile);
        }
    }

    /**
     * Blocks on file IO.
     *
     * @return The lyrics imported for the video id, or null if there are none.
     */
    @Nullable
    public static Lyrics load(@Nullable String videoId) {
        if (videoId == null || videoId.isEmpty()) {
            return null;
        }
        File file = fileFor(videoId);
        if (file == null || !file.isFile() || file.length() > MAX_TTML_BYTES) {
            return null;
        }
        try {
            return parse(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
        } catch (Exception ex) {
            Logger.printException(() -> "load failure", ex);
            return null;
        }
    }

    @Nullable
    private static Lyrics parse(String ttml) {
        Lyrics lyrics = TTMLParser.ttmlToLyrics(ttml, PROVIDER_NAME, null);
        return lyrics == null || lyrics.isEmpty() ? null : lyrics;
    }

    @Nullable
    private static File fileFor(String videoId) {
        File directory = LyricsDirectories.directory(LyricsDirectories.IMPORTED);
        return directory == null ? null : new File(directory, videoId + EXTENSION);
    }

    private static String readFully(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int read;
        int count = 0;
        while ((read = in.read(buffer)) != -1) {
            count += read;
            if (count > MAX_TTML_BYTES) throw new IOException("TTML file too large");
            out.write(buffer, 0, read);
        }
        return out.toString(StandardCharsets.UTF_8.name());
    }
}
