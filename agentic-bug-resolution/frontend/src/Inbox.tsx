import { useState } from "react";
import { date, filterRuns, group, shortId } from "./data";
import type { Run } from "./data";
import { Badge, go, Label, message } from "./ui";

export default function Inbox({
  runs,
  start,
}: {
  runs: Run[];
  start: (id: string) => Promise<void>;
}) {
  const [filter, setFilter] = useState("All issues"),
    [query, setQuery] = useState(""),
    [busy, setBusy] = useState(""),
    [error, setError] = useState("");
  const visible = filterRuns(runs, filter, query);
  return (
    <>
      <div className="titleRow">
        <div>
          <Label>Investigations</Label>
          <h1>Issue inbox</h1>
        </div>
        <button className="primary" onClick={() => go("new")}>
          ＋ New issue
        </button>
      </div>
      <div className="stats">
        {[
          ["Open issues", "Open"],
          ["Investigating", "Investigating"],
          ["Ready for review", "Ready for review"],
        ].map(([title, g], i) => (
          <button
            className={"stat st" + i}
            key={g}
            onClick={() => setFilter(g)}
          >
            <Label>{title}</Label>
            <strong>{runs.filter((r) => group(r.status) === g).length}</strong>
          </button>
        ))}
      </div>
      <div className="toolbar">
        <h2>
          Issues <em>{runs.length}</em>
        </h2>
        <input
          aria-label="Search issues"
          type="search"
          placeholder="Search issues…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <div className="tabs">
        {[
          "All issues",
          "Open",
          "Investigating",
          "Ready for review",
          "Needs attention",
        ].map((t) => (
          <button
            className={filter === t ? "selected" : ""}
            onClick={() => setFilter(t)}
            key={t}
          >
            {t}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="list">
        {visible.map((r) => (
          <article className="issue" key={r.id}>
            <div className="issueText">
              <small>
                {shortId(r)} <b>·</b> {r.ticket.source}
              </small>
              <a href={"#run/" + r.id}>{r.ticket.title}</a>
              <span>
                {r.repository?.name || "Repository pending"} <b>·</b>{" "}
                {date(r.created)}
              </span>
            </div>
            <Badge status={r.status} />
            {r.status === "Inbox" ? (
              <button
                disabled={busy === r.id}
                onClick={async () => {
                  setBusy(r.id);
                  try {
                    await start(r.id);
                  } catch (e) {
                    setError(message(e));
                  } finally {
                    setBusy("");
                  }
                }}
              >
                Investigate →
              </button>
            ) : (
              <a className="action" href={"#run/" + r.id}>
                Open →
              </a>
            )}
          </article>
        ))}
        {!visible.length && (
          <div className="empty">
            <div className="emptyMark">▤</div>
            <h3>
              {runs.length ? "No matching issues" : "Your inbox is ready"}
            </h3>
            <p>
              {runs.length
                ? "Try another filter or search term."
                : "Add a bug report to start your first investigation."}
            </p>
            {!runs.length && (
              <button onClick={() => go("new")}>Create an issue</button>
            )}
          </div>
        )}
      </div>
    </>
  );
}
