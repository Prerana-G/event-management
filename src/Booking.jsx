import React, { useEffect, useRef, useState } from 'react';
import { calculateTotal, validateBooking } from '../shared/booking.js';
import './booking.css';

const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const money = (cents) => currency.format(cents / 100);

function eventDate(event) {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone: event.timeZone,
  }).format(new Date(event.date));
}

function Icon({ type, size = 18 }) {
  const paths = {
    close: <path d="m6 6 12 12M18 6 6 18" />,
    next: <path d="M4 12h15m-6-6 6 6-6 6" />,
    minus: <path d="M5 12h14" />,
    plus: <path d="M5 12h14m-7-7v14" />,
    check: <path d="m5 12 4 4L19 6" />,
    date: (
      <>
        <rect x="3" y="5" width="18" height="16" rx="2" />
        <path d="M7 3v4m10-4v4M3 10h18" />
      </>
    ),
    location: (
      <>
        <path d="M19 10c0 5-7 11-7 11s-7-6-7-11a7 7 0 0 1 14 0Z" />
        <circle cx="12" cy="10" r="2.3" />
      </>
    ),
    ticket: (
      <>
        <path d="M3 5h18v5a2 2 0 0 0 0 4v5H3v-5a2 2 0 0 0 0-4Z" />
        <path d="M15 6v2m0 3v2m0 3v2" />
      </>
    ),
  };
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[type]}
    </svg>
  );
}

function EventMeta({ event }) {
  return (
    <div className="bk-meta">
      <span>
        <Icon type="date" size={15} />
        {eventDate(event)}
      </span>
      <span>
        <Icon type="location" size={15} />
        {event.venue}, {event.city}
      </span>
    </div>
  );
}

function amountLine(quantity, priceCents) {
  return `${quantity} ${quantity === 1 ? 'ticket' : 'tickets'} × ${money(priceCents)}`;
}

export function Booking({ event, onClose, onBooked }) {
  const [step, setStep] = useState('details');
  const [quantity, setQuantity] = useState('1');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [error, setError] = useState('');
  const [serverAvailable, setServerAvailable] = useState(null);
  const [sending, setSending] = useState(false);
  const [booking, setBooking] = useState(null);
  const dialog = useRef(null);
  const title = useRef(null);
  const pending = useRef(false);
  const attempt = useRef(null);
  const available = serverAvailable ?? event.available;
  const count = Number(quantity);
  const validCount = Number.isSafeInteger(count) && count > 0 && count <= available;
  const total = validCount ? money(calculateTotal(event.priceCents, count)) : '—';

  useEffect(() => {
    const element = dialog.current;
    const previous = document.activeElement;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    element.showModal();
    return () => {
      element.close();
      document.body.style.overflow = oldOverflow;
      if (previous instanceof HTMLElement && previous.isConnected)
        previous.focus({ preventScroll: true });
    };
  }, []);

  useEffect(() => {
    title.current?.focus({ preventScroll: true });
    if (dialog.current) dialog.current.scrollTop = 0;
  }, [step]);

  function close() {
    if (!pending.current) onClose();
  }

  async function confirm() {
    if (pending.current) return;
    const fields = { eventId: event.id, quantity: count, name: name.trim(), email: email.trim() };
    const signature = JSON.stringify(fields);
    if (attempt.current?.signature !== signature) {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      const id = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
      attempt.current = { signature, id };
    }

    pending.current = true;
    setSending(true);
    setError('');
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let result;
    try {
      const response = await fetch('/api/bookings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...fields, requestId: attempt.current.id }),
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) {
        if (data.code === 'INSUFFICIENT_AVAILABILITY' && Number.isSafeInteger(data.available)) {
          setServerAvailable(data.available);
          setQuantity(String(Math.min(count, data.available)));
          setStep('details');
        }
        setError(data.error || 'Your booking could not be confirmed. Please try again.');
        return;
      }
      if (!data.booking?.reference) throw new Error('Invalid booking response');
      result = data.booking;
    } catch {
      setError('We couldn’t confirm your booking. Check your connection and try again.');
      return;
    } finally {
      clearTimeout(timer);
      pending.current = false;
      setSending(false);
    }
    setBooking(result);
    setStep('confirmed');
    onBooked(result, event);
  }

  function review(e) {
    e.preventDefault();
    if (!validCount) return;
    try {
      validateBooking({ eventId: event.id, quantity: count, name, email });
    } catch (validationError) {
      setError(validationError.message);
      return;
    }
    setError('');
    setStep('review');
  }

  return (
    <dialog
      ref={dialog}
      className="bk-dialog"
      aria-labelledby="bk-event-title"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          const rect = e.currentTarget.getBoundingClientRect();
          if (
            e.clientX < rect.left ||
            e.clientX > rect.right ||
            e.clientY < rect.top ||
            e.clientY > rect.bottom
          )
            close();
        }
      }}
    >
      <header className="bk-poster">
        <img src={event.image} alt="" />
        <div className="bk-poster-text">
          <span className="bk-category">{event.category}</span>
          <h2 id="bk-event-title" ref={step === 'details' ? title : null} tabIndex={-1}>
            {event.title}
          </h2>
        </div>
        <button
          type="button"
          className="bk-close"
          aria-label="Close booking"
          onClick={close}
          disabled={sending}
        >
          <Icon type="close" />
        </button>
      </header>
      <div className="bk-body">
        <EventMeta event={event} />
        {error && (
          <p className="bk-error" role="alert">
            {error}
          </p>
        )}
        {step === 'details' && (
          <>
            <p className="bk-description">{event.description}</p>
            {available > 0 ? (
              <form onSubmit={review}>
                <div className="bk-ticket-row">
                  <div>
                    <label htmlFor="bk-quantity">Ticket quantity</label>
                    <span className="bk-sub">
                      {money(event.priceCents)} each · {available} available
                    </span>
                  </div>
                  <div className="bk-stepper">
                    <button
                      aria-label="Decrease quantity"
                      type="button"
                      disabled={count <= 1}
                      onClick={() => setQuantity(String(Math.max(1, count - 1)))}
                    >
                      <Icon type="minus" size={16} />
                    </button>
                    <input
                      id="bk-quantity"
                      type="number"
                      min="1"
                      max={available}
                      step="1"
                      required
                      value={quantity}
                      onChange={(e) => setQuantity(e.target.value)}
                    />
                    <button
                      aria-label="Increase quantity"
                      type="button"
                      disabled={count >= available}
                      onClick={() => setQuantity(String(Math.min(available, Math.max(1, count + 1))))}
                    >
                      <Icon type="plus" size={16} />
                    </button>
                  </div>
                </div>
                <div className="bk-contact">
                  <label>
                    Full name
                    <input
                      autoComplete="name"
                      required
                      maxLength={100}
                      pattern={'.*\\S.*'}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </label>
                  <label>
                    Email address
                    <input
                      type="email"
                      autoComplete="email"
                      required
                      maxLength={254}
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                    />
                  </label>
                </div>
                <div className="bk-total">
                  <span>Total</span>
                  <strong>{total}</strong>
                </div>
                <button className="bk-primary" type="submit">
                  Review booking <Icon type="next" />
                </button>
              </form>
            ) : (
              <div className="bk-unavailable">
                <h3>Sold out</h3>
                <p>All tickets for this event have been booked.</p>
                <button type="button" className="bk-secondary" onClick={close}>
                  Back to events
                </button>
              </div>
            )}
          </>
        )}
        {step === 'review' && (
          <section className="bk-step">
            <h3 tabIndex={-1} ref={title}>
              Review your booking
            </h3>
            <dl className="bk-receipt">
              <div>
                <dt>Full name</dt>
                <dd>{name.trim()}</dd>
              </div>
              <div>
                <dt>Email address</dt>
                <dd>{email.trim()}</dd>
              </div>
              <div>
                <dt>Tickets</dt>
                <dd>{amountLine(count, event.priceCents)}</dd>
              </div>
            </dl>
            <div className="bk-total">
              <span>Total</span>
              <strong>{total}</strong>
            </div>
            <button className="bk-primary" type="button" disabled={sending} onClick={confirm}>
              {sending ? 'Confirming…' : 'Confirm booking'} <Icon type="next" />
            </button>
            <button
              className="bk-secondary bk-back"
              type="button"
              disabled={sending}
              onClick={() => {
                setStep('details');
                setError('');
              }}
            >
              Edit booking
            </button>
            {sending && (
              <span className="bk-sr" role="status">
                Confirming your booking
              </span>
            )}
          </section>
        )}
        {step === 'confirmed' && booking && (
          <section className="bk-step">
            <div className="bk-success">
              <span>
                <Icon type="check" />
              </span>
              <h3 tabIndex={-1} ref={title}>
                Booking confirmed
              </h3>
            </div>
            <p className="bk-description">You can find this booking in My Tickets.</p>
            <dl className="bk-receipt">
              <div>
                <dt>Booking reference</dt>
                <dd className="bk-reference">{booking.reference}</dd>
              </div>
              <div>
                <dt>Tickets</dt>
                <dd>{booking.quantity}</dd>
              </div>
              <div>
                <dt>Total</dt>
                <dd>{money(booking.totalCents)}</dd>
              </div>
            </dl>
            <button type="button" className="bk-primary" onClick={close}>
              Back to events <Icon type="next" />
            </button>
          </section>
        )}
      </div>
    </dialog>
  );
}

export function Tickets({ tickets, onExplore }) {
  return (
    <section className="bk-tickets" aria-labelledby="bk-tickets-title">
      <h1 id="bk-tickets-title">My Tickets</h1>
      {tickets.length === 0 ? (
        <div className="bk-empty">
          <span className="bk-empty-icon">
            <Icon type="ticket" size={30} />
          </span>
          <h2>No tickets yet</h2>
          <p>Your confirmed bookings will appear here on this device.</p>
          <button className="bk-primary" type="button" onClick={onExplore}>
            Explore events <Icon type="next" />
          </button>
        </div>
      ) : (
        <ul className="bk-ticket-list">
          {tickets.map(({ event, booking }) => (
            <li key={booking.reference} className="bk-pass">
              <img src={event.image} alt="" />
              <div className="bk-pass-main">
                <span className="bk-category">{event.category}</span>
                <h2>{event.title}</h2>
                <EventMeta event={event} />
              </div>
              <dl className="bk-pass-stub">
                <div>
                  <dt>Booking reference</dt>
                  <dd className="bk-reference">{booking.reference}</dd>
                </div>
                <div>
                  <dt>
                    {booking.quantity} {booking.quantity === 1 ? 'ticket' : 'tickets'}
                  </dt>
                  <dd>{money(booking.totalCents)}</dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
