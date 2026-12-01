import React from 'react';

const paths = {
  discover: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m15.7 8.3-2.5 5-4.9 2.4 2.4-4.9Z" />
    </>
  ),
  ticket: (
    <>
      <path d="M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4Z" />
      <path d="M15 7v2m0 2v2m0 2v2" />
    </>
  ),
  pin: (
    <>
      <path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 0 1 14 0Z" />
      <circle cx="12" cy="10" r="2.4" />
    </>
  ),
  calendar: (
    <>
      <rect x="3.5" y="5" width="17" height="16" rx="2" />
      <path d="M8 3v4m8-4v4M4 10h16" />
    </>
  ),
  down: <path d="m7 10 5 5 5-5" />,
  left: <path d="m14 6-6 6 6 6" />,
  right: <path d="m10 6 6 6-6 6" />,
  arrow: <path d="M5 12h14m-6-6 6 6-6 6" />,
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="m16 16 4.5 4.5" />
    </>
  ),
  featured: <path d="m13.1 2-8 12h6l-.7 8 8.5-13h-6Z" />,
  'All events': (
    <>
      <rect x="3.5" y="3.5" width="6" height="6" rx="1" />
      <rect x="14.5" y="3.5" width="6" height="6" rx="1" />
      <rect x="3.5" y="14.5" width="6" height="6" rx="1" />
      <rect x="14.5" y="14.5" width="6" height="6" rx="1" />
    </>
  ),
  Music: (
    <>
      <path d="M9 16.5V6l11-2v10.5M9 9l11-2" />
      <ellipse cx="6" cy="17.5" rx="3" ry="2.5" />
      <ellipse cx="17" cy="15.5" rx="3" ry="2.5" />
    </>
  ),
  Comedy: (
    <>
      <rect x="8" y="2" width="8" height="13" rx="4" />
      <path d="M5 10a7 7 0 0 0 14 0m-7 7v4m-4 0h8" />
    </>
  ),
  Arts: (
    <>
      <path d="M21 11c0 3.6-2.5 4.4-5 3.8-2.5-.7-3.2.6-2.4 2.4.9 2.1-.4 3.8-2.4 3.8A9 9 0 1 1 21 11Z" />
      <path d="M7.5 9h.01M11 6.7h.01M15.2 7.5h.01M17.3 11h.01" strokeWidth="2.9" />
    </>
  ),
  Food: (
    <>
      <path d="M4 3v5c0 4 6 4 6 0V3M7 3v18m12 0V3c-4 2-5 8-5 10h5" />
    </>
  ),
  Outdoors: (
    <>
      <path d="m2 19 7-13 4 7 3-5 6 11Z" />
      <path d="m6 12 3 1 2-2" />
    </>
  ),
  sort: (
    <>
      <path d="M3 6h17M3 12h11M3 18h6" />
    </>
  ),
};
export function Icon({ name, size = 18 }) {
  return (
    <svg
      className="ui-icon"
      aria-hidden="true"
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[name]}
    </svg>
  );
}
export function Brand() {
  return (
    <span className="brand">
      <svg width="39" height="37" aria-hidden="true" viewBox="0 0 40 37">
        <g transform="translate(2 18.5) skewX(-15)" fill="currentColor">
          <rect y="-7" width="6" height="14" rx="1.5" />
          <rect x="9" y="-16" width="6" height="32" rx="1.5" />
          <rect x="18" y="-11" width="6" height="22" rx="1.5" />
          <rect x="27" y="-6" width="6" height="12" rx="1.5" />
        </g>
      </svg>
      <span>nightlist</span>
    </span>
  );
}
