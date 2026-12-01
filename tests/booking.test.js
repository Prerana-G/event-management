import assert from 'node:assert/strict';
import test from 'node:test';
import { BookingError, calculateTotal, validateBooking } from '../shared/booking.js';

const input = { eventId: 'neon-after-hours', quantity: 2, name: '  Robin Chen ', email: ' robin@example.com  ' };

test('booking validation normalizes contact details and supports single-name contacts', () => {
  assert.deepEqual(validateBooking({ ...input, name: '  Robin  ' }), {
    eventId: input.eventId, quantity: 2, name: 'Robin', email: 'robin@example.com', requestId: null,
  });
});

test('booking validation rejects missing events, invalid quantities, and invalid contact details', () => {
  const invalidInputs = [
    null, [], {}, { ...input, eventId: '' },
    ...[0, -1, 1.5, '2', Infinity, Number.MAX_SAFE_INTEGER + 1].map(quantity => ({ ...input, quantity })),
    ...['', '   ', null, 'x'.repeat(101)].map(name => ({ ...input, name })),
    ...['', 'not-an-email', 'robin@', 'r @test.com', 'x'.repeat(250) + '@test.com'].map(email => ({ ...input, email })),
    { ...input, requestId: '   ' },
  ];
  for (const value of invalidInputs) {
    assert.throws(() => validateBooking(value), error => error instanceof BookingError && error.status === 400);
  }
});

test('price calculation keeps totals in integer cents, including free tickets', () => {
  assert.equal(calculateTotal(1999, 3), 5997);
  assert.equal(calculateTotal(10, 3), 30);
  assert.equal(calculateTotal(0, 2), 0);
});

test('price calculation rejects fractional cents, negatives, invalid quantities, and overflow', () => {
  for (const [price, quantity] of [[-1, 1], [1.5, 1], [100, 0], [100, 1.2], [Number.MAX_SAFE_INTEGER, 2]]) {
    assert.throws(() => calculateTotal(price, quantity));
  }
});
