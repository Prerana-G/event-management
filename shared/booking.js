export class BookingError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function invalid(message) {
  return new BookingError(400, 'INVALID_BOOKING', message);
}

export function validateBooking(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    throw invalid('Send a booking with an event, ticket quantity, name, and email.');
  }
  const { eventId, quantity, requestId } = input;
  const name = typeof input.name === 'string' ? input.name.trim() : '';
  const email = typeof input.email === 'string' ? input.email.trim() : '';

  if (typeof eventId !== 'string' || !eventId.trim() || eventId.length > 128) {
    throw invalid('Select an event to book.');
  }
  if (!Number.isSafeInteger(quantity) || quantity < 1) {
    throw invalid('Choose a whole number of tickets greater than zero.');
  }
  if (!name || name.length > 100) {
    throw invalid('Enter a contact name of up to 100 characters.');
  }
  if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    throw invalid('Enter a valid email address.');
  }
  if (requestId !== undefined && (typeof requestId !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(requestId))) {
    throw invalid('The booking request identifier is invalid.');
  }
  return { eventId: eventId.trim(), quantity, name, email, requestId: requestId ?? null };
}

export function calculateTotal(priceCents, quantity) {
  if (!Number.isSafeInteger(priceCents) || priceCents < 0) {
    throw new RangeError('Ticket price must be a nonnegative number of whole cents.');
  }
  if (!Number.isSafeInteger(quantity) || quantity < 1) {
    throw invalid('Choose a whole number of tickets greater than zero.');
  }
  const total = priceCents * quantity;
  if (!Number.isSafeInteger(total)) throw invalid('The booking total is too large.');
  return total;
}
