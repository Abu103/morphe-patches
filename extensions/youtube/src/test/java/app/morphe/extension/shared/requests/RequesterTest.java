/*
 * Copyright 2026 Morphe.
 * https://github.com/MorpheApp/morphe-patches
 *
 * See the included NOTICE file for GPLv3 Section 7 terms that apply to this code.
 */

package app.morphe.extension.shared.requests;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * The response size cap in {@link Requester}: bodies are parsed whole into memory,
 * so the cap is the only thing between an endless response and an out of memory crash.
 */
public class RequesterTest {

    private static final int MAX_RESPONSE_BYTES = 16 * 1024 * 1024;

    @Test
    public void responseAtTheLimitIsRead() throws IOException {
        String result = Requester.parseString(new FakeConnection(new GeneratingInputStream(MAX_RESPONSE_BYTES)));

        assertEquals(MAX_RESPONSE_BYTES, result.length());
    }

    @Test
    public void responseOverTheLimitIsRejected() throws IOException {
        try {
            Requester.parseString(new FakeConnection(new GeneratingInputStream(MAX_RESPONSE_BYTES + 1L)));
            fail("Expected an IOException for an oversized response");
        } catch (IOException expected) {
            assertEquals("Response too large", expected.getMessage());
        }
    }

    @Test
    public void bytesOverTheLimitAreRejected() throws IOException {
        try {
            Requester.parseBytes(new FakeConnection(new GeneratingInputStream(MAX_RESPONSE_BYTES + 1L)));
            fail("Expected an IOException for an oversized response");
        } catch (IOException expected) {
            assertEquals("Response too large", expected.getMessage());
        }
    }

    @Test
    public void disconnectHappensWhenParsingFails() throws IOException {
        FakeConnection connection = new FakeConnection(new GeneratingInputStream(MAX_RESPONSE_BYTES + 1L));

        try {
            Requester.parseStringAndDisconnect(connection);
            fail("Expected an IOException for an oversized response");
        } catch (IOException expected) {
            assertTrue(connection.disconnected);
        }
    }

    /** An endless source of zero bytes, stopping after the given count. */
    private static final class GeneratingInputStream extends InputStream {
        private long remaining;

        GeneratingInputStream(long count) {
            this.remaining = count;
        }

        @Override
        public int read() {
            if (remaining <= 0) return -1;
            remaining--;
            return 0;
        }

        @Override
        public int read(byte[] buffer, int offset, int length) {
            if (remaining <= 0) return -1;
            int count = (int) Math.min(length, remaining);
            remaining -= count;
            return count;
        }
    }

    private static final class FakeConnection extends HttpURLConnection {
        private final InputStream input;
        private boolean disconnected;

        FakeConnection(InputStream input) throws IOException {
            super(new URL("https://example.com"));
            this.input = input;
        }

        @Override
        public void disconnect() {
            disconnected = true;
        }

        @Override
        public void connect() {
        }

        @Override
        public boolean usingProxy() {
            return false;
        }

        @Override
        public InputStream getInputStream() {
            return input;
        }
    }
}
