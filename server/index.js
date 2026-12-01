import { fileURLToPath } from 'node:url';
import { createApi } from './api.js';
import { openStore } from './store.js';

const filename = process.env.BOOKING_DB_PATH || fileURLToPath(new URL('../data/bookings.sqlite', import.meta.url));
const port = Number(process.env.PORT || 3001);
const host = process.env.HOST || '127.0.0.1';
const store = openStore(filename);
const server = createApi(store);
server.listen(port, host, () => {
  console.log(`Booking API listening at http://${host}:${server.address().port}`);
});
for (const signal of ['SIGTERM', 'SIGINT']) {
  process.once(signal, () => server.close(() => store.close()));
}
