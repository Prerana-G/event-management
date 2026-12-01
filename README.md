# Nightlist

Nightlist is a React event discovery and ticket booking app with a Node.js API and a SQLite database. The catalog includes six sample events with venue-local dates, USD ticket prices, and available, low-stock, and sold-out examples.

## Install

Use Node.js 24 or newer and npm. From the project directory, install the locked dependencies.

```sh
npm ci
```

## Run the app

Start the frontend and backend together.

```sh
npm run dev
```

Open [Nightlist at 127.0.0.1:5173](http://127.0.0.1:5173). Vite forwards `/api` requests to the backend at `127.0.0.1:3001`. Press Ctrl+C in the terminal to stop both services.

To run the services in separate terminals, start the API in the first terminal and Vite in the second.

```sh
npm run server
```

```sh
npm run frontend
```

Set `HOST` to choose a bind address and `PORT` to change the API port. For example, `PORT=3101 npm run dev -- --port 5200` starts the API on port 3101 and the frontend on port 5200. With separate terminals, use the same environment settings in both, or set `API_ORIGIN` on the frontend to the API’s full origin.

Choose an event, select a ticket quantity, and enter a name and email. Review the total and confirm to receive a booking reference. **My tickets** keeps receipts on the current browser. This sample records reservations without collecting payment or sending email.

## Storage and booking behavior

The API creates `data/bookings.sqlite` on first start and seeds events with dates relative to that first launch. Bookings, dates, and remaining capacity survive restarts. Set `BOOKING_DB_PATH` to a new file to try a fresh sample catalog while preserving existing bookings. The catalog hides events after they start.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/events` | Upcoming events in date order, including remaining capacity |
| GET | `/api/events/:id` | Event details and current availability |
| POST | `/api/bookings` | Confirmed reservation with a reference and total in cents |

Booking requests include `eventId`, `quantity`, `name`, `email`, and an optional `requestId`. The frontend supplies a request ID and reuses it when retrying the same booking. A retry returns the original reference if the reservation already succeeded. The backend validates contact details and quantity, calculates totals using integer cents, and reserves tickets in one database transaction. An inventory conflict returns HTTP 409 and the remaining quantity.

## Run the tests

Install Playwright’s Chromium browser once, then run the full suite.

```sh
npx playwright install chromium
npm test
```

On a machine with Google Chrome installed, the following command runs the suite using Chrome instead.

```sh
PW_BROWSER_CHANNEL=chrome npm test
```

- `npm run test:unit` runs validation, pricing, and HTTP API tests, including concurrent booking attempts and database persistence.
- `npm run test:e2e` runs Playwright browser regressions. They cover checkout through confirmation, saved receipts after reload, overbooking, changing availability, recovery from a failed event fetch and a lost booking response, mobile sold-out behavior, and an empty catalog.
- `npm run build` produces the frontend bundle in `dist/`.

The browser suite starts its own frontend and API on ports 4300 and 4301 and creates a temporary database. You can run it while the development app is running. Fonts and event artwork are bundled locally.
