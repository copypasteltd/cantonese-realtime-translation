import test from 'node:test';
import assert from 'node:assert/strict';
import { prepareMicrophoneStream } from '../../apps/web/src/capture-stream.mjs';
import { createApiClient } from '../../apps/web/src/api.mjs';

// These are contract-shaped authorization responses, not audio/caption evidence.
const trackGrant = { track: { id: 'trk_scope_1', epoch: 27, lease_generation: 0, sample_rate: 16000 }, stream_token: 'unit-initial-grant', expires_in: 75, ws_url: '/v1/streams' };
const renewalGrant = { stream_token: 'unit-renewed-grant', expires_in: 60, track_id: 'trk_scope_1' };
class OptionsOnlyStream { constructor(options) { this.options = options; } }
const callbacks = { onTrack() {}, onEvent() {}, onState() {}, onError() {} };

test('web prepares with issued TTL and renewal POST uses original session/track with cookie CSRF and empty JSON', async () => {
  const calls = []; let selectedSession = 'ses_original';
  const api = createApiClient({ getCsrf: () => 'unit-csrf', fetchImpl: async (path, options) => {
    calls.push({ path, options }); return { ok: true, status: 200, json: async () => path.endsWith('/renew') ? renewalGrant : trackGrant };
  } });
  const stream = await prepareMicrophoneStream({ api, AudioStreamClient: OptionsOnlyStream, sessionId: selectedSession, clientInstance: 'web-unit-client', origin: 'https://caption.example', isCurrent: () => true, ...callbacks });
  assert.equal(stream.options.expiresIn, 75); assert.equal(stream.options.token, trackGrant.stream_token);
  assert.equal(stream.options.url, 'wss://caption.example/v1/streams'); assert.equal(stream.options.epoch, 27);
  selectedSession = 'ses_later';
  assert.deepEqual(await stream.options.renewToken(), renewalGrant);
  assert.equal(calls[0].path, '/v1/sessions/ses_original/tracks');
  assert.deepEqual(JSON.parse(calls[0].options.body), { source_type: 'mic', client_instance: 'web-unit-client' });
  assert.equal(calls[1].path, '/v1/sessions/ses_original/tracks/trk_scope_1/renew'); assert.equal(calls[1].options.method, 'POST'); assert.equal(calls[1].options.body, '{}');
  assert.equal(calls[1].options.headers['X-CSRF-Token'], 'unit-csrf'); assert.equal(calls[1].options.credentials, 'same-origin');
  assert.equal(calls[1].options.headers.Authorization, undefined);
});

test('retired stream callbacks cannot update UI or stop another run and cannot request another renewal', async () => {
  let current = true; const calls = [], events = [];
  const stream = await prepareMicrophoneStream({ api: async path => { calls.push(path); return trackGrant; }, AudioStreamClient: OptionsOnlyStream, sessionId: 'ses_original', clientInstance: 'web-unit-client', origin: 'https://caption.example', isCurrent: () => current,
    onTrack: track => events.push(track.id), onState: value => events.push(value.state), onEvent: value => events.push(value.type), onError: error => events.push(error.message) });
  stream.options.onState({ state: 'connected' }); assert.deepEqual(events, ['trk_scope_1', 'connected']);
  current = false; stream.options.onState({ state: 'ended' }); stream.options.onEvent({ type: 'audio.ack' }); stream.options.onError(new Error('retired'));
  await assert.rejects(stream.options.renewToken(), error => error.code === 'stream_ending');
  assert.equal(calls.length, 1); assert.deepEqual(events, ['trk_scope_1', 'connected']);
});

test('a track grant received after invalidation cannot write its track label', async () => {
  let resolve, current = true, labels = 0;
  const preparing = prepareMicrophoneStream({ api: () => new Promise(yes => { resolve = yes; }), AudioStreamClient: OptionsOnlyStream, sessionId: 'ses_original', clientInstance: 'web-unit-client', origin: 'https://caption.example', isCurrent: () => current, ...callbacks, onTrack() { labels++; } });
  current = false; resolve(trackGrant); const stream = await preparing;
  assert.equal(labels, 0); assert.ok(stream instanceof OptionsOnlyStream);
});
