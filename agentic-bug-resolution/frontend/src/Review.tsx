import { useEffect, useState } from "react";
import { api, artifacts, date, group, shortId } from "./data";
import type { Catalog, Check, EventRow, Run } from "./data";
import { Badge, Label, message } from "./ui";

function CheckRow({ c, id }: { c: Check; id: string }) {
  return (
    <details className="check">
      <summary>
        <span className={"dot " + c.outcome} />
        <strong>{c.check}</strong>
        <small>{c.phase}</small>
        <span>{c.outcome}</span>
      </summary>
      <div>
        {c.argv && <code>{c.argv.join(" ")}</code>}
        {c.exit_code !== undefined && (
          <p>Exit code {c.exit_code ?? "unavailable"}</p>
        )}
        {c.expected !== undefined && (
          <p>
            Expected <b>{c.expected}</b> · Observed{" "}
            <b>{c.observed ?? "unavailable"}</b>
          </p>
        )}
        {c.detail && <pre>{c.detail}</pre>}
        <div className="links">
          {(["log", "screenshot", "trace"] as const).map(
            (k) =>
              c[k] && (
                <a href={artifacts(id, c[k]!)} key={k}>
                  Download {k}
                </a>
              ),
          )}
          {c.services?.map((s, i) => (
            <a key={i} href={artifacts(id, s.log)}>
              Service {i + 1} log
            </a>
          ))}
        </div>
      </div>
    </details>
  );
}
export default function Review({
  id,
  catalog,
  start,
  refresh,
}: {
  id: string;
  catalog: Catalog;
  start: (id: string, repo?: string) => Promise<void>;
  refresh: () => Promise<void>;
}) {
  const [r, setR] = useState<Run | null>(null),
    [events, setEvents] = useState<EventRow[]>([]),
    [tab, setTab] = useState("Overview"),
    [repo, setRepo] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [patch, setPatch] = useState("");
  useEffect(() => {
    let alive = true;
    const reload = () =>
      api<Run>("runs/" + id)
        .then((v) => {
          if (alive) setR(v);
        })
        .catch((e) => {
          if (alive) setError(message(e));
        });
    void reload();
    const s = new EventSource("/api/runs/" + id + "/events");
    s.onmessage = (e) => {
      const row = JSON.parse(e.data) as EventRow;
      setEvents((prev) => [...prev, row]);
      if (["status", "check", "repository"].includes(row.stage)) void reload();
    };
    const timer = setInterval(reload, 8000);
    return () => {
      alive = false;
      s.close();
      clearInterval(timer);
    };
  }, [id]);
  useEffect(() => {
    if (tab === "Patch" && r?.result.patch) {
      let active = true;
      fetch(artifacts(id, r.result.patch))
        .then(async (v) => {
          if (!v.ok) throw Error("Cannot read patch");
          return v.text();
        })
        .then((v) => {
          if (active) setPatch(v);
        })
        .catch((e) => setError(message(e)));
      return () => {
        active = false;
      };
    }
  }, [tab, id, r?.result.patch, r?.status]);
  if (!r) return <p>{error || "Opening investigation…"}</p>;
  const begin = async () => {
    setBusy(true);
    setError("");
    try {
      await start(id, repo || undefined);
      setR(await api<Run>("runs/" + id));
      await refresh();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const result = r.result,
    diag = result.diagnosis,
    checks = result.checks || [];
  const groups = ["browser", "unit", "regression", "build"];
  return (
    <>
      <a className="back" href="#inbox">
        ← Issue inbox
      </a>
      <div className="titleRow">
        <div>
          <Label>
            {shortId(r)} · {r.ticket.source}
          </Label>
          <h1 className="issueTitle">{r.ticket.title}</h1>
        </div>
      </div>
      <div className="reviewActions">
        <Badge status={r.status} />
        {r.status !== "Choose repository" &&
          group(r.status) !== "Investigating" && (
            <button className="primary" disabled={busy} onClick={begin}>
              {r.status === "Inbox" ? "Investigate →" : "Investigate again"}
            </button>
          )}
        {result.patch && (
          <a className="action" href={artifacts(id, result.patch)}>
            Download patch ↓
          </a>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {r.reason && <p className="notice">{r.reason}</p>}
      {r.status === "Choose repository" && (
        <div className="panel">
          <h2>Select a repository</h2>
          {r.candidates?.map((c) => (
            <p key={c.id}>
              <strong>{c.name}</strong> · {c.reasons?.join(" · ")}
            </p>
          ))}
          <select
            aria-label="Repository selection"
            value={repo}
            onChange={(e) => setRepo(e.target.value)}
          >
            <option value="">Select project</option>
            {catalog.repositories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} — {c.location}
              </option>
            ))}
          </select>{" "}
          <button disabled={busy || !repo} onClick={begin}>
            Continue
          </button>{" "}
          <a href="#repositories">Register a project</a>
        </div>
      )}
      <div className="tabs">
        {["Overview", "Timeline", "Verification", "Patch", "Report"].map(
          (t) => (
            <button
              key={t}
              className={tab === t ? "selected" : ""}
              onClick={() => setTab(t)}
            >
              {t}
            </button>
          ),
        )}
      </div>
      {tab === "Overview" && (
        <>
          <div className="panel">
            <Label>Selected repository</Label>
            <h2>{r.repository?.name || "Awaiting discovery"}</h2>
            {r.base && <code>{r.base}</code>}
            {r.reasons?.map((v) => (
              <p key={v}>{v}</p>
            ))}
          </div>
          <div className="panel">
            <Label>Root cause</Label>
            {diag ? (
              <>
                <h2>{diag.function}</h2>
                <code>{diag.file}</code>
                <p>{diag.cause}</p>
                <p>{diag.change}</p>
              </>
            ) : (
              <p>The diagnosis appears after reproduction and repair.</p>
            )}
          </div>
          {result.changed && (
            <div className="panel">
              <h2>Changed files</h2>
              {result.changed.map((v) => (
                <p key={v}>
                  <code>{v}</code>
                </p>
              ))}
            </div>
          )}
        </>
      )}
      {tab === "Timeline" && (
        <div className="panel timeline">
          {events.map((e, i) => (
            <article key={i}>
              <small>
                {date(e.time)} · {e.stage}
                {e.event_type ? " / " + e.event_type : ""}
              </small>
              <strong>{e.message}</strong>
              {e.detail && <p>{e.detail}</p>}
            </article>
          ))}
        </div>
      )}
      {tab === "Verification" && (
        <>
          <div className="panel">
            <Label>Saved assertion</Label>
            <p>{result.assertion || "Waiting for a reproduction plan."}</p>
            {result.assertion && (
              <a href={artifacts(id, "tests/plan.json")}>
                Download frozen plan
              </a>
            )}
            {result.coverage_gap && (
              <p className="notice">{result.coverage_gap}</p>
            )}
          </div>
          {[...groups, "setup"].map((k) => {
            const rows = checks.filter((c) =>
              k === "setup" ? c.check.startsWith("setup-") : c.check === k,
            );
            return (
              (rows.length > 0 || result.required?.includes(k)) && (
                <div className="panel" key={k}>
                  <h2>
                    {
                      {
                        browser: "Browser reproduction",
                        unit: "Native unit tests",
                        regression: "Regression test",
                        build: "Build",
                        setup: "Dependency setup",
                      }[k]
                    }
                  </h2>
                  {rows.map((c, i) => (
                    <CheckRow key={i} c={c} id={id} />
                  ))}
                  {!rows.length && <p>Required check has not run.</p>}
                </div>
              )
            );
          })}
        </>
      )}
      {tab === "Patch" && (
        <div className="panel">
          <h2>Proposed changes</h2>
          {result.patch ? (
            <pre className="diff">{patch || "Loading patch…"}</pre>
          ) : (
            <p>A patch will appear after Codex makes a repair.</p>
          )}
        </div>
      )}
      {tab === "Report" && (
        <div className="panel">
          {(
            [
              "description",
              "steps",
              "expected",
              "actual",
              "version",
              "repository",
              "stack",
            ] as const
          ).map((k) => (
            <div key={k}>
              <Label>{k}</Label>
              <p className="multiline">{r.ticket[k] || "Unspecified"}</p>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
