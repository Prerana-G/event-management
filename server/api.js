import { createServer } from 'node:http';
import { BookingError } from '../shared/booking.js';

const bodyLimit = 16 * 1024;
const tooLarge = () => new BookingError(413, 'PAYLOAD_TOO_LARGE', 'The booking request is too large.');

async function readBookingBody(request) {
  if (request.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'application/json') {
    throw new BookingError(415, 'UNSUPPORTED_MEDIA_TYPE', 'Send the booking as application/json.');
  }
  if (Number(request.headers['content-length']) > bodyLimit) throw tooLarge();
  const chunks = [];
  let size = 0;
  for await (const chunk of request.iterator({ destroyOnReturn: false })) {
    size += chunk.length;
    if (size > bodyLimit) throw tooLarge();
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
  } catch {
    throw new BookingError(400, 'INVALID_JSON', 'The booking request contains invalid JSON.');
  }
}

export function createApi(store) {
  return createServer(async (request, response) => {
    function send(status, body) {
      response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
      response.end(JSON.stringify(body));
    }
    try {
      const path = new URL(request.url, 'http://localhost').pathname;
      if (request.method === 'GET' && path === '/api/events') {
        return send(200, { events: store.listEvents() });
      }
      const detail = /^\/api\/events\/([a-z0-9-]+)$/.exec(path);
      if (request.method === 'GET' && detail) {
        return send(200, { event: store.getEvent(detail[1]) });
      }
      if (request.method === 'POST' && path === '/api/bookings') {
        const { booking, created } = store.book(await readBookingBody(request));
        return send(created ? 201 : 200, { booking });
      }
      send(404, { code: 'NOT_FOUND', error: 'This API endpoint could not be found.' });
    } catch (error) {
      request.resume();
      if (error instanceof BookingError) {
        return send(error.status, { code: error.code, error: error.message, ...error.details });
      }
      console.error('Booking API error:', error.message);
      send(500, { code: 'INTERNAL_ERROR', error: 'The request could not be completed. Please try again.' });
    }
  });
}
