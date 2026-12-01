import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Icon, Brand } from './Icons.jsx';
import { Booking, Tickets } from './Booking.jsx';
import './styles.css';

const all = 'All events';
const receiptKey = 'nightlist.tickets.v1';
const featuredIds = ['neon-after-hours', 'the-late-set', 'sunday-sessions'];
const dateText = (event, options) =>
  new Intl.DateTimeFormat('en-US', { timeZone: event.timeZone, ...options }).format(
    new Date(event.date),
  );
const shortDate = (event) => dateText(event, { weekday: 'short', month: 'short', day: 'numeric' });
const time = (event) => dateText(event, { hour: 'numeric', minute: '2-digit' });
const price = (cents) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: cents % 100 ? 2 : 0,
  }).format(cents / 100);

function readTickets() {
  try {
    const saved = JSON.parse(localStorage.getItem(receiptKey) || '[]');
    return Array.isArray(saved)
      ? saved.filter((item) => item?.booking?.reference && item?.event?.id)
      : [];
  } catch {
    return [];
  }
}

function Header({ view, navigate, cities, city, onCity }) {
  return (
    <header className="site-header">
      <div className="page-width header-inner">
        <button className="brand-link" aria-label="Nightlist home" onClick={() => navigate('discover')}>
          <Brand />
        </button>
        <nav aria-label="Main navigation" className="main-nav">
          <button
            onClick={() => navigate('discover')}
            aria-current={view === 'discover' ? 'page' : undefined}
          >
            <Icon name="discover" />
            Discover
          </button>
          <button
            onClick={() => navigate('tickets')}
            aria-current={view === 'tickets' ? 'page' : undefined}
          >
            <Icon name="ticket" />
            My tickets
          </button>
        </nav>
        <label className="city-filter">
          <Icon name="pin" size={16} />
          <span aria-hidden="true">{city || 'All cities'}</span>
          <Icon name="down" size={14} />
          <select
            aria-label="Filter events by city"
            value={city}
            onChange={(e) => onCity(e.target.value)}
          >
            <option value="">All cities</option>
            {cities.map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
      </div>
    </header>
  );
}

function Featured({ events, onOpen }) {
  const [index, setIndex] = useState(0);
  const position = index % events.length;
  const event = events[position];
  const [first, ...rest] = event.title.split(' ');
  const image = event.id === 'neon-after-hours' ? '/images/neon-feature.jpg' : event.image;
  return (
    <section className="feature" aria-label="Featured events" aria-roledescription="carousel">
      <img className="feature-image" key={image} src={image} alt="" fetchPriority="high" />
      <div className="feature-content" aria-live="polite" aria-atomic="true">
        <div className="feature-label">
          <Icon name="featured" size={13} /> Featured event
        </div>
        <h1 aria-label={event.title}>
          {first}
          <em>{rest.join(' ')}</em>
        </h1>
        <div className="feature-meta">
          <span>
            <Icon name="calendar" size={15} />
            {shortDate(event)}
          </span>
          <i aria-hidden="true" />
          <span>
            <Icon name="pin" size={15} />
            {event.venue}, {event.city.split(',')[0]}
          </span>
        </div>
        <button className="feature-cta" onClick={() => onOpen(event)}>
          {event.available ? 'Get tickets' : 'View event'}
          <Icon name="arrow" size={17} />
        </button>
      </div>
      {events.length > 1 && (
        <div className="carousel-nav">
          <span className="slide-counter" aria-label={`Slide ${position + 1} of ${events.length}`}>
            <strong>{String(position + 1).padStart(2, '0')}</strong>
            <b>/</b>
            {String(events.length).padStart(2, '0')}
          </span>
          <button
            aria-label="Previous featured event"
            onClick={() => setIndex((position + events.length - 1) % events.length)}
          >
            <Icon name="left" size={17} />
          </button>
          <button
            aria-label="Next featured event"
            onClick={() => setIndex((position + 1) % events.length)}
          >
            <Icon name="right" size={17} />
          </button>
        </div>
      )}
    </section>
  );
}

function EventCard({ event, onOpen }) {
  const availability = !event.available
    ? 'Sold out'
    : event.available <= 10
      ? `Only ${event.available} left`
      : 'Available';
  const stockClass = !event.available ? 'none' : event.available <= 10 ? 'low' : 'available';
  return (
    <article className="event-card">
      <div className="card-photo">
        <img src={event.image} alt="" loading="lazy" />
        <span className="category-tag">
          <Icon name={event.category} size={13} />
          {event.category}
        </span>
        <div className="date-stamp" aria-hidden="true">
          <span>{dateText(event, { month: 'short' })}</span>
          <strong>{dateText(event, { day: '2-digit' })}</strong>
        </div>
      </div>
      <div className="card-main">
        <h3>
          <button aria-label={`View ${event.title}`} onClick={() => onOpen(event)}>
            {event.title}
          </button>
        </h3>
        <p>
          <Icon name="calendar" size={15} />
          <time dateTime={event.date}>
            {shortDate(event)} <span className="date-separator">·</span> {time(event)}
          </time>
        </p>
        <p>
          <Icon name="pin" size={15} />
          {event.venue}, {event.city.split(',')[0]}
        </p>
      </div>
      <div className="card-footer">
        <span className="card-price">
          {price(event.priceCents)} <span>/ ticket</span>
        </span>
        <span className={`stock ${stockClass}`}>
          <i aria-hidden="true" />
          {availability}
        </span>
      </div>
    </article>
  );
}

function Status({ heading, description, button, onAction, loading = false }) {
  return (
    <div className="catalog-status" role={loading ? 'status' : undefined}>
      {loading ? (
        <span className="loader" />
      ) : (
        <span className="status-icon">
          <Icon name="ticket" size={27} />
        </span>
      )}
      <h2>{heading}</h2>
      {description && <p>{description}</p>}
      {button && (
        <button className="feature-cta" onClick={onAction}>
          {button}
        </button>
      )}
    </div>
  );
}

function App() {
  const [events, setEvents] = useState([]);
  const [status, setStatus] = useState('loading');
  const [reload, setReload] = useState(0);
  const [category, setCategory] = useState(all);
  const [city, setCity] = useState('');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('date');
  const [view, setView] = useState(window.location.hash === '#tickets' ? 'tickets' : 'discover');
  const [selected, setSelected] = useState(null);
  const [tickets, setTickets] = useState(readTickets);

  useEffect(() => {
    const readRoute = () => {
      setView(window.location.hash === '#tickets' ? 'tickets' : 'discover');
      setSelected(null);
    };
    window.addEventListener('hashchange', readRoute);
    return () => window.removeEventListener('hashchange', readRoute);
  }, []);
  useEffect(() => {
    document.title = view === 'tickets' ? 'My tickets — Nightlist' : 'Nightlist — Discover events';
  }, [view]);
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    async function load() {
      try {
        const res = await fetch('/api/events', { signal: controller.signal });
        if (!res.ok) throw new Error('Event request failed');
        const data = await res.json();
        if (!Array.isArray(data.events)) throw new Error('Invalid event catalog');
        if (active) {
          setEvents(data.events);
          setStatus('ready');
        }
      } catch {
        if (active) setStatus('error');
      } finally {
        clearTimeout(timeout);
      }
    }
    load();
    return () => {
      active = false;
      clearTimeout(timeout);
      controller.abort();
    };
  }, [reload]);
  function navigate(to) {
    window.location.hash = to === 'tickets' ? 'tickets' : 'discover';
    setView(to);
    window.scrollTo({ top: 0 });
  }
  function onBooked(booking, event) {
    // Only keep the receipt fields needed to display a ticket on this device.
    const { reference, quantity, totalCents } = booking;
    const next = [
      { booking: { reference, quantity, totalCents }, event },
      ...readTickets().filter((item) => item.booking.reference !== reference),
    ];
    setTickets((previous) => [
      ...next,
      ...previous.filter(
        (item) => !next.some((saved) => saved.booking.reference === item.booking.reference),
      ),
    ]);
    try {
      localStorage.setItem(receiptKey, JSON.stringify(next));
    } catch {
      /* The current session still displays the reservation. */
    }
    setReload((value) => value + 1);
  }
  function resetFilters() {
    setQuery('');
    setCategory(all);
    setCity('');
  }
  const cities = [...new Set(events.map((e) => e.city))].sort();
  const categories = [all, ...new Set(events.map((e) => e.category))];
  const cityEvents = events.filter((e) => !city || e.city === city);
  const featured = featuredIds.map((id) => cityEvents.find((e) => e.id === id)).filter(Boolean);
  const listings = cityEvents.filter(
    (e) =>
      (category === all || e.category === category) &&
      `${e.title} ${e.venue} ${e.city} ${e.category}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  listings.sort((a, b) =>
    sort === 'price'
      ? a.priceCents - b.priceCents
      : sort === 'price-desc'
        ? b.priceCents - a.priceCents
        : Date.parse(a.date) - Date.parse(b.date),
  );
  return (
    <>
      <a
        className="skip-link"
        href="#main"
        onClick={(click) => {
          click.preventDefault();
          document.getElementById('main').focus();
        }}
      >
        Skip to content
      </a>
      <Header
        view={view}
        navigate={navigate}
        cities={cities}
        city={city}
        onCity={(next) => {
          setCity(next);
          if (view !== 'discover') navigate('discover');
        }}
      />
      <main className="page-width" id="main" tabIndex={-1}>
        {view === 'tickets' ? (
          <Tickets tickets={tickets} onExplore={() => navigate('discover')} />
        ) : status === 'loading' ? (
          <Status heading="Loading events…" loading />
        ) : status === 'error' ? (
          <Status
            heading="Couldn’t load events"
            description="Check your connection and try again."
            button="Try again"
            onAction={() => {
              setStatus('loading');
              setReload((value) => value + 1);
            }}
          />
        ) : !events.length ? (
          <Status heading="No upcoming events" description="Check back for new dates." />
        ) : (
          <>
            {cityEvents.length > 0 && (
              <Featured
                key={city}
                events={featured.length ? featured : cityEvents.slice(0, 3)}
                onOpen={setSelected}
              />
            )}
            <section className="catalog" aria-labelledby="upcoming-title">
              <div className="catalog-heading">
                <h2 id="upcoming-title">
                  Upcoming events<span aria-hidden="true">.</span>
                </h2>
                <label className="search">
                  <Icon name="search" size={17} />
                  <input
                    type="search"
                    aria-label="Search events"
                    placeholder="Search events"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
              </div>
              <div className="catalog-toolbar">
                <div className="filters" role="group" aria-label="Event categories">
                  {categories.map((value) => (
                    <button
                      key={value}
                      onClick={() => setCategory(value)}
                      aria-pressed={category === value}
                    >
                      <Icon name={value} size={15} />
                      {value}
                    </button>
                  ))}
                </div>
                <label className="sort">
                  <Icon name="sort" size={16} />
                  <span>
                    {sort === 'date'
                      ? 'Date'
                      : sort === 'price'
                        ? 'Price: low to high'
                        : 'Price: high to low'}
                  </span>
                  <Icon name="down" size={13} />
                  <select
                    aria-label="Sort events"
                    value={sort}
                    onChange={(e) => setSort(e.target.value)}
                  >
                    <option value="date">Date</option>
                    <option value="price">Price: low to high</option>
                    <option value="price-desc">Price: high to low</option>
                  </select>
                </label>
              </div>
              <p className="sr-only" role="status">
                {listings.length} matching events
              </p>
              {listings.length ? (
                <div className="event-grid">
                  {listings.map((event) => (
                    <EventCard key={event.id} event={event} onOpen={setSelected} />
                  ))}
                </div>
              ) : (
                <Status
                  heading="No matching events"
                  description="Try another search, city, or category."
                  button="Clear filters"
                  onAction={resetFilters}
                />
              )}
            </section>
          </>
        )}
      </main>
      {selected && (
        <Booking
          key={selected.id}
          event={selected}
          onClose={() => {
            setSelected(null);
            setReload((value) => value + 1);
          }}
          onBooked={onBooked}
        />
      )}
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);
