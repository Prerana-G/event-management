import { randomBytes } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { BookingError, calculateTotal, validateBooking } from '../shared/booking.js';
import { seedEvents } from './events.js';

const publicBookingColumns = 'reference, eventId, quantity, name, email, totalCents, createdAt';

export function openStore(filename) {
  if (filename !== ':memory:') mkdirSync(dirname(filename), { recursive: true, mode: 0o700 });
  const db = new DatabaseSync(filename);
  db.exec(`
    PRAGMA busy_timeout = 5000;
    PRAGMA foreign_keys = ON;
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS events (
      id TEXT PRIMARY KEY,
      title TEXT NOT NULL, category TEXT NOT NULL, date TEXT NOT NULL,
      venue TEXT NOT NULL, city TEXT NOT NULL, timeZone TEXT NOT NULL,
      priceCents INTEGER NOT NULL CHECK (priceCents >= 0),
      available INTEGER NOT NULL CHECK (available >= 0),
      description TEXT NOT NULL, image TEXT NOT NULL
    ) STRICT;
    CREATE TABLE IF NOT EXISTS bookings (
      reference TEXT PRIMARY KEY,
      requestId TEXT UNIQUE,
      eventId TEXT NOT NULL REFERENCES events(id),
      quantity INTEGER NOT NULL CHECK (quantity > 0),
      name TEXT NOT NULL, email TEXT NOT NULL,
      totalCents INTEGER NOT NULL CHECK (totalCents >= 0),
      createdAt TEXT NOT NULL
    ) STRICT;
  `);

  function transaction(work) {
    db.exec('BEGIN IMMEDIATE');
    try {
      const result = work();
      db.exec('COMMIT');
      return result;
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  }

  transaction(() => {
    if (db.prepare('SELECT 1 FROM events LIMIT 1').get()) return;
    const insert = db.prepare(`INSERT INTO events (id, title, category, date, venue, city, timeZone,
      priceCents, available, description, image) VALUES ($id, $title, $category, $date, $venue, $city,
      $timeZone, $priceCents, $available, $description, $image)`);
    for (const event of seedEvents()) insert.run(event);
  });

  function getEvent(id) {
    const event = db.prepare('SELECT * FROM events WHERE id = ?').get(id);
    if (!event) throw new BookingError(404, 'EVENT_NOT_FOUND', 'This event could not be found.');
    return event;
  }

  function book(input) {
    const { eventId, quantity, name, email, requestId } = validateBooking(input);
    return transaction(() => {
      if (requestId) {
        const existing = db.prepare('SELECT ' + publicBookingColumns + ' FROM bookings WHERE requestId = ?').get(requestId);
        if (existing) {
          if (existing.eventId !== eventId || existing.quantity !== quantity || existing.name !== name || existing.email !== email) {
            throw new BookingError(409, 'REQUEST_ID_CONFLICT', 'These booking details differ from the confirmed request.');
          }
          return { booking: existing, created: false };
        }
      }
      const event = getEvent(eventId);
      if (Date.parse(event.date) <= Date.now()) {
        throw new BookingError(409, 'EVENT_STARTED', 'This event has already started.');
      }
      if (quantity > event.available) {
        throw new BookingError(409, 'INSUFFICIENT_AVAILABILITY',
          event.available ? 'There are fewer tickets available than you requested.' : 'This event has sold out.',
          { available: event.available });
      }
      const booking = {
        reference: 'BK-' + randomBytes(6).toString('hex').toUpperCase(),
        eventId, quantity, name, email,
        totalCents: calculateTotal(event.priceCents, quantity),
        createdAt: new Date().toISOString(),
      };
      db.prepare('UPDATE events SET available = available - ? WHERE id = ?').run(quantity, eventId);
      db.prepare(`INSERT INTO bookings (reference, requestId, eventId, quantity, name, email, totalCents, createdAt)
        VALUES ($reference, $requestId, $eventId, $quantity, $name, $email, $totalCents, $createdAt)`).run({ ...booking, requestId });
      return { booking, created: true };
    });
  }

  return {
    getEvent,
    listEvents: () => db.prepare("SELECT * FROM events WHERE unixepoch(date) > unixepoch('now') ORDER BY unixepoch(date), id").all(),
    book,
    close: () => db.close(),
  };
}
