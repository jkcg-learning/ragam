import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {after, before, test} from 'node:test';
import {chromium} from 'playwright-core';

const origin = 'http://localhost:3000';
const assetDir = new URL('../public/ragam/', import.meta.url);
const staticAssets = new Map([
  ['/ragam/', ['index.html', 'text/html']],
  ['/ragam/ragam.css', ['ragam.css', 'text/css']],
  ['/ragam/ragam.js', ['ragam.js', 'text/javascript']],
  ['/ragam/ragam-live.js', ['ragam-live.js', 'text/javascript']],
]);
const mockVoice = `export function openVoice({onEvent}) {
  window.voiceResults = [];
  window.voiceEvent = onEvent;
  return { start: () => onEvent('ready'), close() {}, sync() {},
    musicResult(id, result) { voiceResults.push({id, result}); } };
}`;

const audio = Buffer.alloc(44 + 8000 * 30 * 2);
audio.write('RIFF', 0);
audio.writeUInt32LE(audio.length - 8, 4);
audio.write('WAVEfmt ', 8);
audio.writeUInt32LE(16, 16);
audio.writeUInt16LE(1, 20);
audio.writeUInt16LE(1, 22);
audio.writeUInt32LE(8000, 24);
audio.writeUInt32LE(16000, 28);
audio.writeUInt16LE(2, 32);
audio.writeUInt16LE(16, 34);
audio.write('data', 36);
audio.writeUInt32LE(audio.length - 44, 40);

const original = {id: '101', title: 'First Song', artist: 'First Artist', artistId: '1001', preview: '/preview/101.wav'};
const pick = (id, title, theme) => ({
  id, title, artist: {name: 'Another Artist'}, preview: `/preview/${id}.wav`,
  reason: {themes: [{theme, playlists: []}]},
});

let browser;
before(async () => {
  browser = await chromium.launch({
    executablePath: process.env.RAGAM_CHROMIUM_PATH,
    args: ['--autoplay-policy=no-user-gesture-required'],
  });
});
after(async () => { await browser?.close(); });

async function openDiscovery(t, recommendations) {
  const page = await browser.newPage();
  const history = [];
  const errors = [];
  const feedback = [];
  page.on('pageerror', (error) => errors.push(error.message));
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  await page.route('**/*', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) return route.abort();
    const path = url.pathname;
    const asset = staticAssets.get(path);
    if (asset) {
      const [name, contentType] = asset;
      return route.fulfill({contentType, body: await readFile(new URL(name, assetDir))});
    }
    if (path === '/ragam/ragam-voice.js') return route.fulfill({contentType: 'text/javascript', body: mockVoice});
    if (path === '/api/session') return route.fulfill({json: {liveVoice: true, chatWithoutLogin: true, csrf: 'fixture'}});
    if (path === '/profile') return route.fulfill({json: {}});
    if (path === '/feedback') {
      feedback.push(request.postDataJSON());
      return route.fulfill({json: {profile: {}}});
    }
    if (path === '/catalog/search') return route.fulfill({json: {tracks: [original]}});
    if (path === '/catalog/track/101') return route.fulfill({json: {album: 'Fixture Album'}});
    if (path === '/recommendations') {
      const themes = url.searchParams.getAll('themes');
      history.push(themes);
      const tracks = await recommendations(themes, url.searchParams);
      return route.fulfill({json: {tracks}});
    }
    if (['/preview/101.wav', '/preview/102.wav', '/preview/103.wav'].includes(path)) {
      const range = /^bytes=(\d+)-(\d*)$/.exec(request.headers().range || '');
      if (range) {
        const start = Number(range[1]);
        const end = range[2] ? Math.min(Number(range[2]), audio.length - 1) : audio.length - 1;
        return route.fulfill({status: 206, contentType: 'audio/wav',
          headers: {'Content-Range': `bytes ${start}-${end}/${audio.length}`, 'Accept-Ranges': 'bytes'},
          body: audio.subarray(start, end + 1)});
      }
      return route.fulfill({contentType: 'audio/wav', body: audio});
    }
    return route.fulfill({status: 404});
  });
  await page.goto(origin + '/ragam/');
  await page.locator('#searchInput').fill('First');
  await page.locator('#searchResults li').first().waitFor();
  await page.locator('#searchInput').press('Enter');
  await page.waitForFunction(() => window.ui.playerSnapshot().playback === 'playing');
  await page.locator('#micBtn').click();
  await page.waitForFunction(() => typeof window.voiceEvent === 'function');
  return {page, history, feedback};
}

async function command(page, action, id, details = {}) {
  await page.evaluate(({action, id, details}) => {
    window.voiceEvent('listening');
    window.voiceEvent('thinking');
    window.voiceEvent('music-command', {id, action, track_id: '101', themes: [], ...details});
  }, {action, id, details});
}

async function result(page, id) {
  await page.waitForFunction((key) => window.voiceResults.some((reply) => reply.id === key), id);
  return page.evaluate((key) => window.voiceResults.find((reply) => reply.id === key).result, id);
}

test('facts, Picks and reply captions preserve the voice session and playing track', async (t) => {
  const {page, feedback} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'calm')]);
  await command(page, 'facts', 'facts');
  assert.deepEqual(await result(page, 'facts'), {ok: true, facts: {album: 'Fixture Album'}});
  await command(page, 'suggest', 'suggest', {themes: ['calm']});
  assert.equal((await result(page, 'suggest')).ok, true);
  await page.locator('#seePicks').click();
  await page.getByRole('button', {name: 'Back to listening'}).click();
  assert.equal(await page.locator('#micBtn').getAttribute('aria-label'), 'End live voice');
  await page.clock.install();
  await page.evaluate(() => {
    window.voiceEvent('speaking');
    window.voiceEvent('reply', 'Released *');
    window.voiceEvent('reply', '*July 11 1975**.');
    window.voiceEvent('drained');
  });
  assert.equal(await page.locator('#caption').textContent(), 'Released July 11, 1975.');
  await page.clock.fastForward(4100);
  assert.equal(await page.locator('#caption').isVisible(), false);
  assert.equal(await page.evaluate(() => window.ui.playerSnapshot().track.id), '101');
  assert.deepEqual(feedback, []);
});

test('an unavailable preview and an unrelated mood fallback leave the current song playing', async (t) => {
  const {page, history} = await openDiscovery(t, (themes) => themes.length ? [pick('102', 'Hardstyle', 'hardstyle')] : []);
  await command(page, 'play', 'unavailable', {
    catalogue_track: {id: '404', title: 'Unavailable', artist: 'Candidate', preview: '/preview/404.wav'},
  });
  assert.equal((await result(page, 'unavailable')).ok, false);
  await page.waitForFunction(() => window.ui.playerSnapshot().playback === 'playing');
  assert.equal(await page.locator('#npTitle').textContent(), original.title);
  await command(page, 'next', 'calm', {themes: ['calm']});
  assert.equal((await result(page, 'calm')).ok, false);
  assert(history.some((themes) => themes.includes('calm')));
  assert.equal(await page.evaluate(() => window.ui.playerSnapshot().track.id), '101');
  await command(page, 'play', 'available', {
    catalogue_track: {id: '103', title: 'Named Preview', artist: 'Candidate', preview: '/preview/103.wav'},
  });
  assert.equal((await result(page, 'available')).track.id, '103');
});

test('next searches a larger pool when the prefetched recommendations are empty', async (t) => {
  const limits = [];
  const {page} = await openDiscovery(t, (_themes, params) => {
    limits.push(params.get('limit'));
    return params.get('limit') === '20' ? [pick('102', 'Fresh choice', 'calm')] : [];
  });
  await command(page, 'next', 'retry-empty');
  const next = await result(page, 'retry-empty');
  assert.equal(next.ok, true);
  assert.equal(next.track.id, '102');
  assert(limits.includes('20'));
});

test('interrupting overlapping rankings restores the last completed picks', async (t) => {
  const requests = new Map();
  const {page, history} = await openDiscovery(t, (themes) => {
    if (themes.includes('first') || themes.includes('second')) {
      return new Promise((resolve) => requests.set(themes[0], resolve));
    }
    return [pick('102', 'Last completed pick', 'calm')];
  });
  await command(page, 'suggest', 'finished', {themes: ['calm']});
  assert.equal((await result(page, 'finished')).ok, true);
  await command(page, 'suggest', 'one', {themes: ['first']});
  await command(page, 'suggest', 'two', {themes: ['second']});
  await expectRequested(page, history, 'first');
  await expectRequested(page, history, 'second');
  requests.get('first')([pick('103', 'Superseded', 'first')]);
  assert.equal((await result(page, 'one')).ok, false);
  await page.evaluate(() => window.voiceEvent('listening'));
  requests.get('second')([pick('103', 'Interrupted', 'second')]);
  assert.equal((await result(page, 'two')).ok, false);
  await page.locator('#seePicks').click();
  assert.equal(await page.locator('#picksLoading').isVisible(), false);
  assert.match(await page.locator('#picks').textContent(), /Last completed pick/);
});

async function expectRequested(page, history, theme) {
  if (!history.some((themes) => themes.includes(theme))) {
    await page.waitForRequest((request) => new URL(request.url()).searchParams.get('themes') === theme);
  }
}

test('asking for suggestions opens the picks once Ragam has finished speaking', async (t) => {
  const {page} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'calm'), pick('103', 'Slow Tide', 'calm')]);
  await command(page, 'suggest', 'more', {themes: ['calm']});
  assert.equal((await result(page, 'more')).ok, true);
  await page.evaluate(() => window.voiceEvent('speaking'));
  assert.equal(await page.evaluate(() => document.body.classList.contains('mode-results')), false);  // not while speaking
  await page.evaluate(() => window.voiceEvent('drained'));
  await page.waitForFunction(() => document.body.classList.contains('mode-results'));
  assert.match(await page.locator('#picks').textContent(), /Quiet Harbour/);
  assert.equal(await page.evaluate(() => window.ui.playerSnapshot().track.id), '101');  // the song keeps playing
});

test('suggestions appear after six seconds even if speech completion never arrives', async (t) => {
  const {page} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'calm')]);
  await page.clock.install();
  await command(page, 'suggest', 'stalled-reply', {themes: ['calm']});
  assert.equal((await result(page, 'stalled-reply')).ok, true);
  await page.evaluate(() => {
    window.voiceEvent('speaking');
    window.voiceEvent('reply', 'Here are a few more tracks that fit your request.');
  });
  await page.clock.fastForward(6100);
  assert.equal(await page.locator('#picks').isVisible(), true);
  assert.match(await page.locator('#picks').textContent(), /Quiet Harbour/);
  assert.equal(await page.locator('#resultsVoiceEnd').isVisible(), true);
  assert.equal(await page.evaluate(() => window.ui.playerSnapshot().track.id), '101');
});

test('the suggestion fallback respects a new turn and manual navigation', async (t) => {
  const {page} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'calm')]);
  await page.clock.install();
  await command(page, 'suggest', 'interrupted', {themes: ['calm']});
  await result(page, 'interrupted');
  await page.evaluate(() => window.voiceEvent('listening'));
  await page.clock.fastForward(6100);
  assert.equal(await page.locator('#picks').isVisible(), false);
  await command(page, 'suggest', 'manual', {themes: ['calm']});
  await result(page, 'manual');
  await page.locator('#seePicks').click();
  await page.getByRole('button', {name: 'Back to listening'}).click();
  await page.evaluate(() => window.voiceEvent('speaking'));
  await page.clock.fastForward(6100);
  assert.equal(await page.locator('#picks').isVisible(), false);
});

test('asking to end the session shows the recap after the goodbye and ends voice', async (t) => {
  const {page} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'calm')]);
  await command(page, 'end', 'bye');
  assert.deepEqual(await result(page, 'bye'), {ok: true, ended: true});
  await page.evaluate(() => window.voiceEvent('speaking'));
  assert.equal(await page.locator('#recap').isVisible(), false);  // not while saying goodbye
  await page.evaluate(() => window.voiceEvent('drained'));
  await page.locator('#recap').waitFor();
  assert.equal(await page.locator('#recapDownload').isVisible(), true);
  assert.equal(await page.locator('#micBtn').getAttribute('aria-label') === 'End live voice', false);  // voice ended
});

test('picks requests carry the listener\'s local time of day', async (t) => {
  const {page} = await openDiscovery(t, () => [pick('102', 'Quiet Harbour', 'late night')]);
  const request = page.waitForRequest((r) => new URL(r.url()).pathname === '/recommendations');
  await command(page, 'suggest', 'now', {themes: ['calm']});
  const moment = new URL((await request).url()).searchParams.get('moment');
  assert.ok(['morning', 'afternoon', 'evening', 'late_night'].includes(moment), moment);
  assert.equal((await result(page, 'now')).ok, true);
});

test('the recap counts new and lesser-known artists met through Ragam', async (t) => {
  const smallBand = {id: '102', title: 'Quiet Harbour', artist: {name: 'Small Band', id: '2002'}, preview: '/preview/102.wav',
    discovery: true, genres: ['Folk'], reason: {themes: [{theme: 'calm', playlists: []}]}};
  const {page} = await openDiscovery(t, () => [smallBand]);
  await page.route('**/catalog/track/102?artist=1', (route) => route.fulfill({json: {artist_catalogue: {fans_on_deezer: 1200}}}));
  await command(page, 'next', 'go');
  assert.equal((await result(page, 'go')).track.id, '102');
  await command(page, 'end', 'bye', {track_id: '102'});  // the song now playing
  assert.deepEqual(await result(page, 'bye'), {ok: true, ended: true});
  await page.evaluate(() => window.voiceEvent('drained'));
  await page.locator('#recap').waitFor();
  const finds = await page.locator('#recapFinds').innerText();
  assert.match(finds, /1\s*new artist\b/);
  assert.match(finds, /1\s*lesser-known/);
  assert.match(finds, /1\s*new genre\b/);
  assert.equal(await page.locator('#recapArtists').textContent(), 'Small Band');
  if (process.env.RAGAM_SCREENSHOT_DIR) {  // optional: look at the card
    await page.setViewportSize({width: 1366, height: 860});
    await page.locator('#recap').screenshot({path: `${process.env.RAGAM_SCREENSHOT_DIR}/recap.png`});
  }
});

test('listening together shows bridge picks for both people and keeps the song', async (t) => {
  const {page} = await openDiscovery(t, () => []);
  let asked;
  await page.route('**/recommendations/blend?*', (route) => {
    asked = JSON.parse(new URL(route.request().url()).searchParams.get('people'));
    route.fulfill({json: {mode: 'bridge', tracks: [{id: '102', title: 'Nascente', artist: {name: 'Céu', id: '2002'},
      preview: '/preview/102.wav', genres: [], discovery: false, reason: {themes: [], blend: {mode: 'bridge',
        between: ['Khruangbin', 'Radiohead'], people: ['Maya', null], playlists: [{title: 'Linhas de baixo'}], playlist_count: 2}}}]}});
  });
  const people = [{name: 'Maya', artists: ['Khruangbin']}, {name: null, artists: ['Radiohead']}];
  await command(page, 'blend', 'duo', {people, listener_words: 'I am with Maya'});
  const reply = await result(page, 'duo');
  assert.deepEqual(reply.tracks.map((x) => x.title), ['Nascente']);
  assert.deepEqual(asked, people);
  await page.evaluate(() => window.voiceEvent('drained'));
  await page.waitForFunction(() => document.body.classList.contains('mode-results'));
  assert.match(await page.locator('#uTheme').textContent(), /Listening together · Maya & you/);
  assert.match(await page.locator('#picks').textContent(), /For both of you · Khruangbin & Radiohead/);
  assert.equal(await page.evaluate(() => window.ui.playerSnapshot().track.id), '101');
});

test('a long sentence in several final chunks is shown whole', async (t) => {
  const {page} = await openDiscovery(t, () => []);
  await page.evaluate(() => {
    window.voiceEvent('listening');
    window.voiceEvent('transcript', "I'm here with my friend Maya.");
    window.voiceEvent('transcript', 'She loves Daft Punk.');
  });
  assert.match(await page.locator('#userWords').textContent(), /I'm here with my friend Maya\. She loves Daft Punk\./);
  await page.evaluate(() => { window.voiceEvent('listening'); window.voiceEvent('transcript', 'Next one.'); });
  assert.doesNotMatch(await page.locator('#userWords').textContent(), /Maya/);  // a new turn starts fresh
});

test('the recap clears old messages but still shows new ones', async (t) => {
  const {page} = await openDiscovery(t, () => []);
  await page.evaluate(() => window.ui.showToast({kind: 'silence', title: 'Old message', body: 'before the recap', action: '', ms: 60000}));
  await page.locator('#recapBtn').click();
  await page.locator('#recap').waitFor();
  assert.equal(await page.locator('#toast').getByText('Old message').count(), 0);
  await page.locator('#recapPlaylist').click();  // nothing liked yet
  await page.locator('#toast').getByText('No likes yet').waitFor();
  assert.equal(await page.locator('#toast').getByText('No likes yet').isVisible(), true);
});
