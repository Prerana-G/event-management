import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

const fields = [
  { key: 'team', label: 'Team', options: 'teams', placeholder: 'All teams' },
  { key: 'owner', label: 'Owner', options: 'owners', placeholder: 'All owners' },
  { key: 'status', label: 'Status', options: 'statuses', placeholder: 'All statuses' },
];
const clearSelection = { team: '', owner: '', status: '' };

function useResource(url) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (!controller.signal.aborted) setResult({ url, attempt, data });
      } catch {
        if (!controller.signal.aborted) setResult({ url, attempt, error: true });
      }
    }
    load();
    return () => controller.abort();
  }, [url, attempt]);
  const current = result?.url === url && result.attempt === attempt ? result : {};
  return { ...current, retry: () => setAttempt(n => n + 1) };
}

function FilterBar({ selection, onChange, options }) {
  const hasSelection = Object.values(selection).some(Boolean);
  return (
    <section aria-label="Request filters" className="filters">
      <div className="filter-fields">
        {fields.map(({ key, label, options: source, placeholder }) => (
          <div className="field" key={key}>
            <label htmlFor={key}>{label}</label>
            <select id={key} value={selection[key]} disabled={!options.data}
              onChange={event => onChange({ ...selection, [key]: event.target.value })}>
              <option value="">{placeholder}</option>
              {(options.data?.[source] ?? []).map(option => <option key={option}>{option}</option>)}
            </select>
          </div>
        ))}
        <button type="button" className="reset" disabled={!hasSelection}
          onClick={() => onChange(clearSelection)}>Reset filters</button>
      </div>
      {options.error && <p className="filter-error" role="alert">Filter options couldn’t load. <button type="button" onClick={options.retry}>Try again</button></p>}
    </section>
  );
}

function Status({ value }) {
  return <span className={'status status-' + value.toLowerCase().replaceAll(' ', '-')}>{value}</span>;
}

function Priority({ value }) {
  const level = { Low: 1, Medium: 2, High: 3 }[value] ?? 0;
  return <span className="priority"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16">
    {[4, 8, 12].map((height, i) => <rect key={height} x={1 + i * 5} y={15 - height} width="3" height={height} rx="1"
      fill={i < level ? 'currentColor' : '#d9dedb'} />)}
  </svg>{value}</span>;
}

function RequestTable({ rows }) {
  return (
    <table aria-label="Service requests">
      <thead><tr>{['Request', 'Owner', 'Team', 'Status', 'Priority'].map(label =>
        <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        <td><span className="request-title">{row.title}</span><span className="request-id">{row.id}</span></td>
        <td><span className="owner"><span className="avatar" aria-hidden="true">{row.owner.slice(0, 1)}</span>{row.owner}</span></td>
        <td>{row.team}</td>
        <td><Status value={row.status} /></td>
        <td><Priority value={row.priority} /></td>
      </tr>)}</tbody>
    </table>
  );
}

function App() {
  const [selection, setSelection] = useState(clearSelection);
  const options = useResource('/api/filters');
  const parameters = new URLSearchParams(Object.entries(selection).filter(([, value]) => value));
  const query = parameters.toString();
  const requests = useResource('/api/requests' + (query ? '?' + query : ''));
  const total = requests.data?.total;

  return <>
    <header className="masthead">
      <div className="frame brand"><img src="/console-mark.svg" width="34" height="34" alt="" /><span>Service Request Console</span></div>
    </header>
    <main className="frame">
      <div className="intro">
        <p className="eyebrow">Operations workspace</p>
        <h1>Requests</h1>
        <p>Track service requests across teams and owners.</p>
      </div>
      <div className="panel">
        <FilterBar selection={selection} onChange={setSelection} options={options} />
        <section aria-labelledby="queue-title" className="queue">
          <div className="queue-heading">
            <h2 id="queue-title">Request queue</h2>
            {total !== undefined && <span className="count" role="status">{total} {total === 1 ? 'request' : 'requests'}</span>}
          </div>
          {requests.error ? <div className="state" role="alert"><strong>Requests couldn’t load.</strong><button type="button" onClick={requests.retry}>Try again</button></div>
            : !requests.data ? <p className="state" role="status">Loading requests…</p>
            : total === 0 ? <div className="state" role="status"><strong>No matching requests</strong><span>Try another filter combination.</span></div>
            : <div className="table-scroll" tabIndex="0" role="region" aria-label="Request queue results"><RequestTable rows={requests.data.items} /></div>}
        </section>
      </div>
    </main>
  </>;
}

createRoot(document.getElementById('root')).render(<App />);
