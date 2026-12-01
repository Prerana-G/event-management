import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';

async function readEvent(request, id) {
  const response = await request.get('/api/events/' + id);
  expect(response.ok()).toBe(true);
  return (await response.json()).event;
}

async function openBooking(page, event) {
  await page.goto('/');
  await page.getByRole('button', { name: 'View ' + event.title, exact: true }).click();
  return page.getByRole('dialog', { name: event.title, exact: true });
}

async function enterContact(dialog) {
  await dialog.getByLabel('Full name').fill('Alex Rivera');
  await dialog.getByLabel('Email address').fill('alex@example.com');
}

test('books two tickets, shows the reference, and remembers the booking on reload', async ({ page, request }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const event = await readEvent(request, 'neon-after-hours');
  const details = await openBooking(page, event);
  await details.getByRole('button', { name: 'Increase quantity' }).click();
  await expect(details.getByLabel('Ticket quantity')).toHaveValue('2');
  await enterContact(details);
  await details.getByRole('button', { name: 'Review booking' }).click();

  const dialog = page.getByRole('dialog');
  const total = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(event.priceCents * 2 / 100);
  await expect(dialog.getByText(total, { exact: true })).toBeVisible();
  await expect(dialog).toContainText('alex@example.com');
  const posted = page.waitForResponse(response => response.url().endsWith('/api/bookings') && response.request().method() === 'POST');
  await dialog.getByRole('button', { name: 'Confirm booking' }).click();
  const response = await posted;
  expect(response.status()).toBe(201);
  const { booking } = await response.json();
  expect(booking.reference).toBeTruthy();
  expect(booking.totalCents).toBe(event.priceCents * 2);
  expect(booking.quantity).toBe(2);
  await expect(dialog.getByRole('heading', { name: 'Booking confirmed' })).toBeVisible();
  await expect(dialog).toContainText(booking.reference);
  await dialog.getByRole('button', { name: 'Back to events' }).click();
  expect((await readEvent(request, event.id)).available).toBe(event.available - 2);

  await page.reload();
  await page.getByRole('button', { name: /my tickets/i }).click();
  await expect(page.getByText(booking.reference, { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: event.title })).toBeVisible();
  expect(errors).toEqual([]);
});

test('the API rejects a quantity above availability and preserves inventory', async ({ request }) => {
  const event = await readEvent(request, 'the-late-set');
  const response = await request.post('/api/bookings', {
    data: {
      eventId: event.id,
      name: 'Alex Rivera',
      email: 'alex@example.com',
      quantity: event.available + 1,
      requestId: randomUUID(),
    },
  });
  expect(response.status()).toBe(409);
  expect((await response.json()).available).toBe(event.available);
  expect((await readEvent(request, event.id)).available).toBe(event.available);
});

test('handles another visitor taking the last tickets while a booking is in review', async ({ page, request }) => {
  const event = await readEvent(request, 'into-the-wild');
  const details = await openBooking(page, event);
  await details.getByRole('button', { name: 'Increase quantity' }).click();
  await enterContact(details);
  await details.getByRole('button', { name: 'Review booking' }).click();

  const otherBooking = await request.post('/api/bookings', {
    data: {
      eventId: event.id, quantity: event.available - 1, name: 'Casey Lee',
      email: 'casey@example.com', requestId: randomUUID(),
    },
  });
  expect(otherBooking.status()).toBe(201);
  await page.getByRole('dialog').getByRole('button', { name: 'Confirm booking' }).click();
  await expect(details.getByRole('alert')).toBeVisible();
  await expect(details.getByLabel('Ticket quantity')).toHaveValue('1');
  await expect(details.getByRole('button', { name: 'Increase quantity' })).toBeDisabled();
  expect((await readEvent(request, event.id)).available).toBe(1);
});

test('recovers from a failed event request when the visitor retries', async ({ page }) => {
  let serviceAvailable = false;
  await page.route('**/api/events', route => serviceAvailable
    ? route.continue()
    : route.fulfill({ status: 503, json: { error: 'Events are temporarily unavailable.' } }));
  await page.goto('/');
  const retry = page.getByRole('button', { name: 'Try again' });
  await expect(retry).toBeVisible();
  serviceAvailable = true;
  await retry.click();
  await expect(page.getByRole('button', { name: 'View Neon After Hours', exact: true })).toBeVisible();
  await expect(retry).toHaveCount(0);
});

test('retrying after a lost booking response returns the same reservation', async ({ page, request }) => {
  const event = await readEvent(request, 'at-the-table');
  const details = await openBooking(page, event);
  await enterContact(details);
  await details.getByRole('button', { name: 'Review booking' }).click();
  let committedBooking;
  await page.route('**/api/bookings', async route => {
    if (committedBooking) return route.continue();
    // The server commits the reservation, but the browser never receives its response.
    const response = await route.fetch();
    expect(response.status()).toBe(201);
    committedBooking = (await response.json()).booking;
    await route.abort('connectionfailed');
  });
  const dialog = page.getByRole('dialog');
  const confirm = dialog.getByRole('button', { name: 'Confirm booking' });
  await confirm.click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await confirm.click();
  await expect(dialog.getByRole('heading', { name: 'Booking confirmed' })).toBeVisible();
  await expect(dialog).toContainText(committedBooking.reference);
  expect((await readEvent(request, event.id)).available).toBe(event.available - 1);
});

test('mobile visitors can inspect a sold-out event and return to their event list', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const details = await openBooking(page, { title: 'Form & Function' });
  await expect(details).toContainText(/sold out/i);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await expect(details.getByRole('button', { name: 'Review booking', disabled: false })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'View Form & Function', exact: true })).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test('shows an empty state when the catalog has no upcoming events', async ({ page }) => {
  await page.route('**/api/events', route => route.fulfill({ json: { events: [] } }));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'No upcoming events' })).toBeVisible();
});
