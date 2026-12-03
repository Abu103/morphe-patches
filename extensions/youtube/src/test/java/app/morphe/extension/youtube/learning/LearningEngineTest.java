package app.morphe.extension.youtube.learning;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.Arrays;
import java.util.List;

public class LearningEngineTest {

    private static final long DAY = LearningEngine.MILLISECONDS_PER_DAY;
    private static final long NOW = 100 * DAY;
    private static final long TEN_MIN = 10 * 60 * 1000;

    @Test
    public void tokenizeDropsStopWordsAndStems() {
        assertEquals(Arrays.asList("cook", "pasta", "recipe"),
                LearningEngine.tokenize("The BEST Cooking Pastas Recipes, 2026"));
    }

    @Test
    public void tokenizeSplitsNoSpaceScriptsIntoPairs() {
        assertEquals(Arrays.asList("料理", "理教", "教室"), LearningEngine.tokenize("料理教室"));
    }

    @Test
    public void signalBuckets() {
        assertEquals(0.0, LearningEngine.signalForWatch(1000, 30_000), 0); // Too short to judge.
        assertEquals(LearningEngine.SKIP_SIGNAL, LearningEngine.signalForWatch(5_000, TEN_MIN), 0);
        assertEquals(1.0, LearningEngine.signalForWatch(TEN_MIN, TEN_MIN), 0);
        assertEquals(0.8, LearningEngine.signalForWatch(TEN_MIN * 7 / 10, TEN_MIN), 0);
    }

    @Test
    public void repeatedSkipsLowerScoreOfSimilarVideos() {
        LearningEngine engine = new LearningEngine();
        final double before = engine.score("Reacting to celebrity drama", "UCdrama", 0, NOW);
        assertEquals(0.0, before, 0);
        for (int i = 0; i < 10; i++) {
            engine.learn("Celebrity drama reaction " + i, "UCdrama", LearningEngine.SKIP_SIGNAL, 0, NOW);
        }
        final double after = engine.score("Celebrity drama explained", "UCdrama", 0, NOW);
        assertTrue(after < -0.7);
        assertTrue(engine.shouldHide(after, 3, 5));
    }

    @Test
    public void finishedVideosRaiseScore() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 4; i++) {
            engine.learn("Rust ownership tutorial", "UCrust", 1.0, 1, NOW);
        }
        assertTrue(engine.score("Rust lifetimes tutorial", "UCrust", 1, NOW) > 0.8);
    }

    @Test
    public void channelIsFoundInBylineText() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 10; i++) {
            engine.learn("Gossip roundup " + i, LearningEngine.cleanKey("Daily Gossip"), LearningEngine.SKIP_SIGNAL, 0, NOW);
        }
        // New title with no shared words. Only the channel in the byline matches.
        final double score = engine.score("Totally different words here", "Daily Gossip  1.2M views  3 days ago", 0, NOW);
        assertTrue(score < -0.4);
        assertEquals(0.0, engine.score("Totally different words here", "Other Channel  1M views", 0, NOW), 0.01);
        // A channel name inside a longer word must not match.
        assertEquals(0.0, engine.score("Totally different words here", "Not Daily Gossipy  1M views", 0, NOW), 0.01);
    }

    @Test
    public void mixedTasteChannelIsNotHidden() {
        LearningEngine engine = new LearningEngine();
        // 70% finished, 30% skipped, repeated.
        for (int i = 0; i < 30; i++) {
            final boolean skipped = i % 10 < 3;
            engine.learn("Tech review gadget " + i, "techchannel",
                    skipped ? LearningEngine.SKIP_SIGNAL : 1.0, 1, NOW);
        }
        final double score = engine.score("Tech review gadget new", "TechChannel 1M views", 1, NOW);
        assertTrue(score > 0);
        assertFalse(engine.shouldHide(score, 5, 25));
    }

    @Test
    public void fewSkipsDoNotHideAChannel() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 25; i++) {
            engine.learn("Filler video number " + i, "other", 1.0, 1, NOW); // Reach the event minimum.
        }
        for (int i = 0; i < 2; i++) {
            engine.learn("Clickbait thing " + i, "clickchannel", LearningEngine.SKIP_SIGNAL, 1, NOW);
        }
        final double score = engine.score("Brand new unrelated title", "ClickChannel 1M views", 1, NOW);
        assertFalse(engine.shouldHide(score, 3, 25));
    }

    @Test
    public void unrelatedVideosAreNotAffected() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 20; i++) {
            engine.learn("Celebrity drama reaction", "UCdrama", LearningEngine.SKIP_SIGNAL, 0, NOW);
        }
        assertEquals(0.0, engine.score("Rust ownership tutorial", "UCrust", 0, NOW), 0.01);
    }

    @Test
    public void neverHidesBeforeEnoughEvents() {
        LearningEngine engine = new LearningEngine();
        engine.learn("Celebrity drama", "UCdrama", LearningEngine.SKIP_SIGNAL, 0, NOW);
        final double score = engine.score("Celebrity drama", "UCdrama", 0, NOW);
        assertFalse(engine.shouldHide(-1.0, 5, 25));
        assertTrue(score < 0);
    }

    @Test
    public void weightsDecayOverTime() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 5; i++) {
            engine.learn("Celebrity drama", "UCdrama", LearningEngine.SKIP_SIGNAL, 0, NOW);
        }
        final double fresh = engine.score("Celebrity drama", "UCdrama", 0, NOW);
        final double old = engine.score("Celebrity drama", "UCdrama", 0, NOW + 180 * DAY);
        assertTrue(Math.abs(old) < Math.abs(fresh) * 0.5);
    }

    @Test
    public void serializeRoundTrip() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 5; i++) {
            engine.learn("Celebrity drama", "UCdrama", LearningEngine.SKIP_SIGNAL, 2, NOW);
        }
        LearningEngine copy = new LearningEngine();
        assertTrue(copy.deserialize(engine.serialize()));
        assertEquals(engine.getEventCount(), copy.getEventCount());
        assertEquals(engine.score("Celebrity drama", "UCdrama", 2, NOW),
                copy.score("Celebrity drama", "UCdrama", 2, NOW), 0.001);
    }

    @Test
    public void corruptDataClearsProfile() {
        LearningEngine engine = new LearningEngine();
        assertFalse(engine.deserialize("garbage"));
        assertEquals(0, engine.getEntryCount());
    }

    @Test
    public void profileStaysBounded() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 4000; i++) {
            engine.learn("alpha" + i + " beta" + i + " gamma" + i, "ch" + i, 1.0, 0, NOW);
        }
        assertTrue(engine.getEntryCount() <= LearningEngine.MAX_ENTRIES);
    }

    @Test
    public void timeBuckets() {
        assertEquals(0, LearningEngine.timeBucket(8, false));
        assertEquals(6, LearningEngine.timeBucket(20, true));
        assertEquals(3, LearningEngine.timeBucket(2, false));
    }

    @Test
    public void wordInEveryTitleCountsLessOnceEnoughTitlesWereSeen() {
        LearningEngine engine = new LearningEngine();
        assertEquals(1.0, engine.commonnessWeight("vlog"), 0.0001);
        for (int i = 0; i < 100; i++) {
            engine.observe("vlog number" + i + " trip");
        }
        assertEquals(LearningEngine.COMMON_MIN_WEIGHT, engine.commonnessWeight("vlog"), 0.0001);
        assertEquals(1.0, engine.commonnessWeight("neverseen"), 0.0001);
    }

    @Test
    public void commonWordsAreNotMistakenForInterestInAnyLanguage() {
        LearningEngine engine = new LearningEngine();
        // "समाचार" starts in every title, like a function word that no list knows about.
        for (int i = 0; i < 100; i++) {
            engine.observe("समाचार विषय" + i + " अलग" + i);
        }
        for (int i = 0; i < 12; i++) {
            engine.learn("समाचार क्रिकेट" + i, "", -1.0, 0, 1_000_000L * (i + 1));
        }
        double common = engine.score("समाचार खेती", "", 0, 20_000_000L);
        double topic = engine.score("तालाब क्रिकेट" + 3, "", 0, 20_000_000L);
        assertTrue("A word in every title must not decide the score", Math.abs(common) < 0.2);
        assertTrue(topic <= 0);
    }

    @Test
    public void frequenciesSurviveSerialization() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 100; i++) {
            engine.observe("vlog number" + i + " trip");
        }
        LearningEngine copy = new LearningEngine();
        assertTrue(copy.deserialize(engine.serialize()));
        assertEquals(LearningEngine.COMMON_MIN_WEIGHT, copy.commonnessWeight("vlog"), 0.0001);
    }

    @Test
    public void profileFromTheFirstVersionStillLoads() {
        LearningEngine engine = new LearningEngine();
        assertTrue(engine.deserialize("morphe-learning-v1\n3\nt:cook\t0.5000\t100\n"));
        assertEquals(3, engine.getEventCount());
        assertEquals(1, engine.getEntryCount());
    }

    @Test
    public void topLearnedSeparatesSkippedFromLikedAndHidesTimeCopies() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 4; i++) {
            engine.learn("cricket highlights", "sports tv", -1.0, 2, 1_000_000L);
            engine.learn("garden pruning", "green thumb", 1.0, 2, 1_000_000L);
        }
        List<LearningEngine.Learned> skipped = engine.topLearned(true, 10, 1_000_000L);
        List<LearningEngine.Learned> liked = engine.topLearned(false, 10, 1_000_000L);
        assertTrue(skipped.size() >= 3);
        assertTrue(skipped.stream().allMatch(l -> l.weight < 0));
        assertTrue(liked.stream().allMatch(l -> l.weight > 0));
        assertTrue(skipped.stream().anyMatch(l -> l.isChannel && l.label.equals("sports tv")));
        assertTrue(skipped.stream().noneMatch(l -> l.key.startsWith("b")));
        assertEquals(1, engine.topLearned(true, 1, 1_000_000L).size());
    }

    @Test
    public void forgetRemovesAWordAndItsTimeOfWeekCopies() {
        LearningEngine engine = new LearningEngine();
        for (int i = 0; i < 4; i++) {
            engine.learn("cricket highlights", "", -1.0, 2, 1_000_000L);
        }
        double before = engine.score("cricket", "", 2, 1_000_000L);
        assertTrue(before < -0.5);
        engine.forget("t:cricket");
        assertEquals(0.0, engine.score("cricket", "", 2, 1_000_000L), 0.0001);
    }

    @Test
    public void blockedChannelIsFoundInTheCardText() {
        LearningEngine engine = new LearningEngine();
        engine.blockChannel("  Sports TV ");
        assertTrue(engine.isBlocked("Sports TV 1.2M views 3 days ago"));
        assertFalse(engine.isBlocked("Esports TVs 1.2M views"));
        assertFalse(engine.isBlocked(""));
        engine.unblockChannel("sports tv");
        assertFalse(engine.isBlocked("Sports TV 1.2M views"));
    }

    @Test
    public void blockedChannelsSurviveSerializationAndClear() {
        LearningEngine engine = new LearningEngine();
        engine.blockChannel("Sports TV");
        LearningEngine copy = new LearningEngine();
        assertTrue(copy.deserialize(engine.serialize()));
        assertEquals(Arrays.asList("sports tv"), copy.getBlockedChannels());
        copy.clear();
        assertTrue(copy.getBlockedChannels().isEmpty());
    }
}
