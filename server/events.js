// Dates are picked once, when a new database is created.
const catalog = [
  {
    id: 'neon-after-hours', title: 'Neon After Hours', category: 'Music',
    venue: 'Brooklyn Steel', city: 'Brooklyn, NY', timeZone: 'America/New_York',
    day: 0, hour: 20, priceCents: 4500, available: 80,
    description: 'Spend a night on the dance floor at Brooklyn Steel. Live electronic sets, deep bass, and an immersive light show carry the party into the evening.',
  },
  {
    id: 'the-late-set', title: 'The Late Set', category: 'Comedy',
    venue: 'The Comedy Store', city: 'Los Angeles, CA', timeZone: 'America/Los_Angeles',
    day: 1, hour: 21, priceCents: 2800, available: 8,
    description: 'Pull up a chair for a rotating lineup of local favorites and visiting stand-ups. Doors open half an hour before the first comic takes the mic.',
  },
  {
    id: 'form-and-function', title: 'Form & Function', category: 'Arts',
    venue: 'Design District Gallery', city: 'Miami, FL', timeZone: 'America/New_York',
    day: 2, hour: 14, priceCents: 1800, available: 0,
    description: 'Meet independent makers and explore a gallery of contemporary objects, furniture, and sculpture. The afternoon includes a conversation with the exhibiting designers.',
  },
  {
    id: 'at-the-table', title: 'At the Table', category: 'Food',
    venue: 'Eastside Supper Club', city: 'Austin, TX', timeZone: 'America/Chicago',
    day: 7, hour: 19, priceCents: 6500, available: 24,
    description: 'Join a communal supper featuring a seasonal menu from neighborhood chefs. Your ticket includes the full tasting menu and a seat at the shared table.',
  },
  {
    id: 'sunday-sessions', title: 'Sunday Sessions', category: 'Music',
    venue: 'Preservation Hall', city: 'New Orleans, LA', timeZone: 'America/Chicago',
    day: 9, hour: 16, priceCents: 3500, available: 52,
    description: 'Ease into Sunday with an intimate afternoon of live jazz. Hear local musicians trade solos and stories in one of the city’s most beloved listening rooms.',
  },
  {
    id: 'into-the-wild', title: 'Into the Wild', category: 'Outdoors',
    venue: 'Forest Park', city: 'Portland, OR', timeZone: 'America/Los_Angeles',
    day: 15, hour: 9, priceCents: 2500, available: 18,
    description: 'Follow a local naturalist on a guided morning walk through the forest. Wear comfortable shoes and bring water for an easy-paced outing beneath the evergreens.',
  },
];

export function seedEvents(now = new Date()) {
  const friday = new Date(now);
  friday.setUTCHours(12, 0, 0, 0);
  friday.setUTCDate(friday.getUTCDate() + 2);
  friday.setUTCDate(friday.getUTCDate() + (5 - friday.getUTCDay() + 7) % 7);

  return catalog.map(({ day, hour, ...event }) => {
    const date = new Date(friday);
    date.setUTCDate(date.getUTCDate() + day);
    const offset = new Intl.DateTimeFormat('en-US', {
      timeZone: event.timeZone, timeZoneName: 'longOffset',
    }).formatToParts(date).find(part => part.type === 'timeZoneName').value.slice(3);
    return {
      ...event,
      date: date.toISOString().slice(0, 10) + 'T' + String(hour).padStart(2, '0') + ':00:00' + offset,
      image: '/images/' + event.id + '.jpg',
    };
  });
}
