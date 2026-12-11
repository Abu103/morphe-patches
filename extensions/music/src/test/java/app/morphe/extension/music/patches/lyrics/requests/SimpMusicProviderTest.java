/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.music.patches.lyrics.requests;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.Before;
import org.junit.Test;

import app.morphe.extension.music.patches.lyrics.LyricsTestEnv;
import app.morphe.extension.music.patches.lyrics.model.TrackInfo;

public class SimpMusicProviderTest {

    @Before
    public void setUp() {
        LyricsTestEnv.bootstrap();
    }

    private static TrackInfo track(String title, String artist) {
        return new TrackInfo(title, artist, "", 200);
    }

    private static JSONObject entry(String title, String artist) throws Exception {
        JSONObject entry = new JSONObject();
        if (title != null) {
            entry.put("songTitle", title);
        }
        if (artist != null) {
            entry.put("artistName", artist);
        }
        entry.put("durationSeconds", 200);
        return entry;
    }

    @Test
    public void exactMatchAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Shape of You", "Ed Sheeran"), track("Shape of You", "Ed Sheeran")));
    }

    @Test
    public void wrongArtistSameTitleRejected() throws Exception {
        assertFalse(SimpMusicProvider.entryMatchesTrack(
                entry("Bul Beni", "Mabel Matiz"), track("Bul Beni", "Emre Aydın")));
    }

    @Test
    public void featuringEntryAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Despacito", "Luis Fonsi & Daddy Yankee"), track("Despacito", "Luis Fonsi")));
    }

    @Test
    public void featuringTrackAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Old Town Road", "Lil Nas X"),
                track("Old Town Road", "Lil Nas X & Billy Ray Cyrus")));
    }

    @Test
    public void remixTitleAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Shape of You (Asher Remix)", "Ed Sheeran"),
                track("Shape of You", "Ed Sheeran")));
    }

    @Test
    public void transliteratedArtistAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Bul Beni", "Emre Aydin"), track("Bul Beni", "Emre Aydın")));
    }

    @Test
    public void transliteratedTitleAccepted() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Señorita", "Shawn Mendes"), track("Senorita", "Shawn Mendes")));
    }

    @Test
    public void missingMetadataPassesThrough() throws Exception {
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry(null, null), track("Bul Beni", "Emre Aydın")));
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry("Bul Beni", null), track("Bul Beni", "Emre Aydın")));
        assertTrue(SimpMusicProvider.entryMatchesTrack(
                entry(null, "Emre Aydin"), track("Bul Beni", "Emre Aydın")));
    }

    @Test
    public void differentSongSameArtistRejected() throws Exception {
        assertFalse(SimpMusicProvider.entryMatchesTrack(
                entry("Thinking Out Loud", "Ed Sheeran"), track("Perfect", "Ed Sheeran")));
    }
}
