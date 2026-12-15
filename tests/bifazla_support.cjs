// Run via test_bifazla_e2e.py with BIFAZLA_SERVER_DIR pointing to the game server.
// Both services and all database fixtures are local and disposable.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { randomBytes, randomUUID } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { tmpdir } = require('node:os');
const { setTimeout: sleep } = require('node:timers/promises');
const gameModule = require('node:module').createRequire(path.resolve('index.js'));

const api = process.env.PLAYTEST_TEST_ORIGIN;
assert.match(api, /^http:\/\/127\.0\.0\.1:\d+$/);
const db = new URL(process.env.POSTGRES_TEST_URL);
assert.ok(['127.0.0.1', '[::1]'].includes(db.hostname) && db.pathname === '/postgres' && !db.search);

const { setup, nextEvent, action } = gameModule('./test/helpers/socket');
const { createClock } = gameModule('./test/helpers/clock');
const { createAdminStore } = gameModule('./test/helpers/storage');
const { createAdminServer } = gameModule('./adminServer');
const { totp } = gameModule('./adminSecurity');
const { RPS_RESULT_DELAY_MS } = gameModule('./config');
const { createPlaytestTelemetry } = gameModule('./playtestTelemetry');
const { prepareBidReceipt } = gameModule('../mobile/src/bidReceipt');

async function json(url, headers, body) {
  const response = await fetch(url, body === undefined ? { headers } : {
    method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  assert.equal(response.status, 200, new URL(url).pathname);
  return response.json();
}

async function openAdmin(t, game, telemetry) {
  const store = await createAdminStore({ key: randomBytes(32) });
  t.after(() => store.close());
  const secret = Array.from(randomBytes(32), n => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[n & 31]).join('');
  const account = { username: 'support-test', password: randomBytes(24).toString('hex') };
  const code = offset => totp(secret, Math.floor(Date.now() / 30000) + offset);
  await store.provision({ ...account, secret, code: code(-1) });
  const panel = createAdminServer({ store, readModel: game.adminReadModel,
    gameSupport: game.repository.gameSupport, playtestTelemetry: telemetry });
  t.after(() => panel.close());
  const origin = new URL(await panel.listen(0)).origin;
  const url = origin + '/admin/api/support/tickets';
  assert.equal((await fetch(url)).status, 401);
  const findings = origin + '/admin/api/playtest/findings';
  assert.equal((await fetch(findings)).status, 401);
  const login = await fetch(origin + '/admin/api/login', {
    method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...account, code: code(0) }),
  });
  assert.equal(login.status, 200);
  const Cookie = login.headers.get('set-cookie').split(';')[0];
  const { csrf } = await login.json();
  const headers = { Cookie, Origin: origin, 'X-Admin-CSRF': csrf };
  const tickets = (suffix = '', body) => json(url + suffix, headers, body);
  tickets.feed = (suffix = '', body) => json(findings + suffix, headers, body);
  tickets.noCsrf = suffix => fetch(findings + suffix, {
    method: 'POST', headers: { Cookie, Origin: origin, 'Content-Type': 'application/json' }, body: '{}',
  });
  return tickets;
}

test('A support ticket can select one of three reconnects without disclosing the review', async t => {
  const runtimeDir = fs.mkdtempSync(path.join(tmpdir(), 'playtest-support-'));
  const telemetry = createPlaytestTelemetry({ poll: false, runtimeDir, env: {
    PLAYTEST_ORIGIN: api, PLAYTEST_BUILD: 'support-test',
    PLAYTEST_INGEST_TOKEN: process.env.PLAYTEST_TEST_WRITER,
    PLAYTEST_ADMIN_TOKEN: process.env.PLAYTEST_TEST_READER,
  } });
  t.after(async () => {
    await telemetry.close();
    fs.rmSync(runtimeDir, { recursive: true, force: true });
  });
  const clock = createClock();
  const env = await setup(t, false, clock, telemetry);
  let { a, b } = await env.privateMatch();
  const start = nextEvent(a, 'room_state', s => s.phase === 'rps_result');
  action(a, 'rps_choice', { choice: 'paper' });
  action(b, 'rps_choice', { choice: 'rock' });
  await start;
  const auction = nextEvent(b, 'room_state', s => s.phase === 'auction');
  clock.advance(RPS_RESULT_DELAY_MS);
  const { matchId } = await auction;
  const token = a.session.sessionToken;
  const traces = [];
  const count = () => fs.readdirSync(path.join(runtimeDir, 'playtest-outbox'))
    .filter(name => name.endsWith('.json')).length;
  // One normal change while offline, one deliberately wrong receipt and one missing receipt.
  for (const [index, bid] of [2, 0, null].entries()) {
    const lost = nextEvent(b, 'room_state', s => !s.players[0].connected);
    a.io.engine.close();
    await lost;
    if (index === 0) {
      const raised = nextEvent(b, 'room_state', s => s.currentBid === 2);
      action(b, 'place_bid');
      await raised;
    }
    clock.advance(500);
    const back = nextEvent(b, 'room_state', s => s.players[0].connected);
    a = await env.connect('websocket', token);
    await back;
    traces.push(a.session.bidCheck);
    assert.equal(a.session.roomState.currentBid, 2);
    if (bid !== null) prepareBidReceipt(a.session)(a, a.session.roomState, bid, 'web-1.0.4');
    const expected = [3, 6, 8][index];
    for (let i = 0; i < 150 && count() < expected; i++) await sleep(20);
    assert.equal(count(), expected);
  }
  const finished = nextEvent(a, 'room_state', s => s.roomClosed);
  b.emit('leave_room');
  await finished;
  await telemetry.flush();
  assert.equal(count(), 0);

  // No support request exists yet. The owner can open the findings independently.
  const admin = await openAdmin(t, env.game, telemetry);
  assert.equal((await admin()).items.length, 0);
  const feed = await admin.feed('?unread=true');
  const found = feed.items.filter(f => f.match_id === matchId);
  assert.deepEqual(found.map(f => f.kind).sort(), ['bid_mismatch', 'repeated_disconnect']);
  const mismatch = found.find(f => f.kind === 'bid_mismatch');
  assert.deepEqual(mismatch.evidence.map(e => e.sample.bid), [2, 2, 0]);
  assert.equal(feed.ai_enabled, false);
  const findingPath = '/' + mismatch.id;
  assert.equal((await admin.noCsrf(findingPath + '/read')).status, 403);
  assert.equal((await admin.noCsrf(findingPath + '/analysis')).status, 403);
  const check = { evidence: mismatch.evidence.map(e => e.id), note: 'Dönüşte eski teklif vardı.' };
  assert.equal((await admin.feed(findingPath + '/analysis', check)).status, 'invalid');
  assert.equal((await admin.feed(findingPath + '/analysis', { ...check, confirmed:true })).status, 'disabled');
  const initial = await admin.feed('/summary');
  assert.equal((await admin.feed(findingPath + '/read', {})).status, 'ok');
  assert.equal((await admin.feed('/summary')).unread, initial.unread - 1);
  assert.equal((await admin.feed('?unread=true')).items.some(f => f.id === mismatch.id), false);
  assert.equal((await admin.feed()).items.find(f => f.id === mismatch.id).read, true);

  const url = env.url + '/api/support/tickets';
  const owner = { Authorization: 'Bearer ' + token };
  const peer = { Authorization: 'Bearer ' + b.session.sessionToken };
  const submission = { requestId: randomUUID(), matchId, issue: 'other', round: null,
    body: 'Private test ' + randomUUID() };
  const ticket = await json(url, owner, submission);
  const retry = await json(url, owner, submission);
  assert.equal(retry.id, ticket.id);
  assert.equal(retry.messages.length, 1);
  const route = '/' + ticket.id;
  assert.deepEqual((await admin()).items.map(item => item.id), [ticket.id]);
  const detail = await admin(route);
  assert.equal(detail.seat, 'A');
  assert.equal(detail.review, null);
  assert.equal(detail.messages[0].body, submission.body);
  const review = await admin(route + '/review', {});
  assert.equal(review.status, 'available');
  assert.equal(review.scope, 'match');
  assert.equal(review.traceId, null);
  assert.deepEqual(review.choices.map(c => c.id).sort(), [...traces].sort());
  assert.equal((await admin(route + '/review', { traceId: randomUUID() })).status, 'missingTrace');
  for (const [index, traceId] of traces.entries()) {
    const result = await admin(route + '/review', { traceId });
    assert.equal(result.observation, ['matched', 'mismatch', 'incomplete'][index]);
    assert.deepEqual(result.evidence.map(e => e.bid), [[1, 2, 2], [2, 2, 0], [2, 2]][index]);
    assert.equal((await admin(route)).traceId, traceId);
  }
  const reply = 'Private reply ' + randomUUID();
  await admin(route + '/reply', { body: reply });
  const conversation = await json(url + route, owner);
  assert.deepEqual(conversation.messages.map(m => m.body), [submission.body, reply]);
  assert.equal(conversation.traceId, undefined);
  assert.equal(conversation.review, undefined);
  assert.deepEqual((await json(url, owner)).items.map(item => item.id), [ticket.id]);
  assert.equal((await fetch(url + route, { headers: peer })).status, 404);
  assert.deepEqual((await json(url, peer)).items, []);
  const report = await telemetry.matchEvents(matchId);
  assert.equal(report.total, 8);
  for (const privateValue of [submission.body, reply, token, a.playerId, b.playerId, ticket.id]) {
    assert.ok(!JSON.stringify(report).includes(privateValue));
  }
  // Push all three reconnects off the default page. The ticket must reopen the old selection.
  const at = new Date(Date.now() + 1000).toISOString();
  const filler = Array.from({ length: 50 }, () => ({
    id:randomUUID(), match_id:matchId, code:'match_connection_lost', build:'support-test',
    round:1, occurred_at:at,
  }));
  await json(api + '/v1/events', { Authorization:'Bearer ' + process.env.PLAYTEST_TEST_WRITER }, { events:filler });
  const latest = await telemetry.matchEvents(matchId);
  assert.equal(latest.total, 58);
  assert.equal(latest.reconnects.length, 0);
  const historical = (await admin(route)).review;
  assert.equal(historical.traceId, traces[2]);
  assert.equal(historical.observation, 'incomplete');
  assert.deepEqual(historical.choices.map(c => c.id).sort(), [...traces].sort());
  const saved = await admin(route + '/review', {traceId:traces[1]});
  assert.deepEqual(saved.evidence.map(e => e.bid), [2, 2, 0]);
  const request = {traceId:traces[1], note:'Dönüşte fiyat farklıydı.', confirmed:true,
    evidence:saved.evidence.map(e => e.id)};
  const analysis = body => admin(route + '/analysis', body);
  assert.equal((await analysis({...request, traceId:traces[2]})).status, 'changed');
  assert.equal((await analysis({...request, confirmed:false})).status, 'invalid');
  assert.equal((await analysis({...request, note:'Telefon 555 111 11 11'})).status, 'invalid');
  assert.equal((await analysis(request)).status, 'disabled');
  assert.equal((await admin(route)).review.observation, 'mismatch');
  assert.equal((await json(url + route, owner)).messages.length, 2);
  assert.deepEqual(env.failures, []);
});
