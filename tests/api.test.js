import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createApi } from '../server/api.js';
import { openStore } from '../server/store.js';

async function launch(t, filename = ':memory:') {
  const store = openStore(filename);
  const server = createApi(store);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const origin = 'http://127.0.0.1:' + server.address().port;
  let closed = false;
  async function close() {
    if (closed) return;
    await new Promise(resolve => server.close(resolve));
    store.close();
    closed = true;
  }
  t.after(close);
  return {
    origin, close,
    event: async id => (await (await fetch(origin + '/api/events/' + id)).json()).event,
    book: async payload => {
      const response = await fetch(origin + '/api/bookings', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      return { status: response.status, ...await response.json() };
    },
  };
}

const booking = { eventId: 'neon-after-hours', quantity: 2, name: 'Robin Chen', email: 'robin@example.com', requestId: 'test-booking' };

test('lists upcoming events and distinguishes a missing event from a sold-out event', async t => {
  const api = await launch(t);
  const { events } = await (await fetch(api.origin + '/api/events')).json();
  assert.equal(events.length, 6);
  assert.ok(events.every(event => Date.parse(event.date) > Date.now()));
  assert.deepEqual(events.map(event => event.date), events.map(event => event.date).sort((a, b) => Date.parse(a) - Date.parse(b)));
  assert.equal((await api.event('form-and-function')).available, 0);
  assert.equal((await fetch(api.origin + '/api/events/missing')).status, 404);
});

test('success returns a reference, uses the server price, and survives a restart', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'booking-api-test-'));
  const filename = join(dir, 'bookings.sqlite');
  try {
    const api = await launch(t, filename);
    const event = await api.event(booking.eventId);
    const confirmed = await api.book({ ...booking, totalCents: 1 });
    assert.equal(confirmed.status, 201);
    assert.equal(confirmed.booking.totalCents, event.priceCents * booking.quantity);
    assert.match(confirmed.booking.reference, /^BK-[A-F0-9]{12}$/);
    await api.close();
    const restarted = await launch(t, filename);
    assert.equal((await restarted.event(booking.eventId)).available, event.available - 2);
    const recovered = await restarted.book(booking);
    assert.equal(recovered.status, 200);
    assert.deepEqual(recovered.booking, confirmed.booking);
    assert.equal((await restarted.event(booking.eventId)).available, event.available - 2);
    assert.equal((await restarted.book({ ...booking, quantity: 3 })).code, 'REQUEST_ID_CONFLICT');
    await restarted.close();
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('overbooking returns current inventory, preserves stock, and allows a corrected request', async t => {
  const api = await launch(t);
  const event = await api.event('the-late-set');
  const rejected = await api.book({ ...booking, eventId: event.id, quantity: event.available + 1 });
  assert.equal(rejected.status, 409);
  assert.equal(rejected.code, 'INSUFFICIENT_AVAILABILITY');
  assert.equal(rejected.available, event.available);
  assert.equal((await api.event(event.id)).available, event.available);
  assert.equal((await api.book({ ...booking, eventId: event.id, quantity: event.available })).status, 201);
  const soldOut = await api.book({ ...booking, eventId: event.id, requestId: 'another-booking' });
  assert.equal(soldOut.status, 409);
  assert.equal(soldOut.available, 0);
});

test('concurrent requests for the final seats yield just one booking', async t => {
  const api = await launch(t);
  const event = await api.event('the-late-set');
  const results = await Promise.all(['last-a', 'last-b'].map(requestId =>
    api.book({ ...booking, eventId: event.id, quantity: event.available, requestId })));
  assert.deepEqual(results.map(result => result.status).sort(), [201, 409]);
  assert.equal((await api.event(event.id)).available, 0);
});

test('malformed JSON and invalid fields produce a recoverable client error', async t => {
  const api = await launch(t);
  const malformed = await fetch(api.origin + '/api/bookings', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{',
  });
  assert.equal(malformed.status, 400);
  assert.equal((await malformed.json()).code, 'INVALID_JSON');
  assert.equal((await api.book({ ...booking, email: '' })).code, 'INVALID_BOOKING');
  assert.equal((await api.book(booking)).status, 201);
});
