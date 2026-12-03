import { ApiError, streamUrl } from './api.mjs';
import { AUDIO_PROFILE_ID } from './shared/audio-profile.mjs';

/** Bind one microphone stream and every renewal to the session/track that created it. */
export async function prepareMicrophoneStream({ api, AudioStreamClient, sessionId, clientInstance, idempotencyKey, onGrant, origin, isCurrent, onTrack, onEvent, onState, onError }) {
  const path = '/v1/sessions/' + encodeURIComponent(sessionId);
  const result = await api(path + '/tracks', { method: 'POST', body: { source_type: 'mic', client_instance: clientInstance }, ...(idempotencyKey ? { idempotencyKey } : {}) });
  if (!result.track?.id || !result.stream_token) throw new ApiError('invalid_track', '音轨授权响应不完整。', 0);
  const trackId = String(result.track.id);
  const trackPath = path + '/tracks/' + encodeURIComponent(trackId);
  const stream = new AudioStreamClient({
    url: streamUrl(result.ws_url || '/v1/streams', origin), token: result.stream_token, epoch: result.track.epoch,
    expiresIn: result.expires_in, enableGapReplay: true, audioProfile: AUDIO_PROFILE_ID,
    renewToken: async () => {
      if (!isCurrent()) throw new ApiError('stream_ending', '音源已停止，不再续签。', 0);
      return await api(trackPath + '/renew', { method: 'POST', body: {} });
    },
    // Closed/retired transports must not report errors or captions into a newer capture.
    onEvent: event => { if (isCurrent()) onEvent(event); },
    onState: value => { if (isCurrent()) onState(value); },
    onError: error => { if (isCurrent()) onError(error); }
  });
  if (isCurrent()) { onGrant?.(); onTrack(result.track); }
  return stream;
}
