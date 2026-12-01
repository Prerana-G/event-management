import { useState } from "react";
import { api, empty } from "./data";
import type { Run, Ticket } from "./data";
import { go, Label, message } from "./ui";

export default function Intake({ refresh }: { refresh: () => Promise<void> }) {
  const [t, setT] = useState<Ticket>({ ...empty }),
    [source, setSource] = useState("manual"),
    [key, setKey] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const set = (k: keyof Ticket, v: string) =>
    setT((prev) => ({ ...prev, [k]: v }));
  const fields: [keyof Ticket, string, boolean][] = [
    ["title", "Issue title", false],
    ["description", "Bug report", true],
    ["steps", "Reproduction steps", true],
    ["expected", "Expected behavior", true],
    ["actual", "Actual behavior", true],
    ["version", "Branch, tag or affected version", false],
    ["repository", "Repository name or path (optional)", false],
    ["stack", "Stack trace", true],
  ];
  return (
    <>
      <Label>Intake</Label>
      <h1>New issue</h1>
      <div className="panel">
        <h2>Report source</h2>
        <div className="tabs">
          {["manual", "jira", "sharepoint", "bugzilla"].map((s) => (
            <button
              key={s}
              className={source === s ? "selected" : ""}
              onClick={() => {
                setSource(s);
                setT({ ...empty });
                setError("");
              }}
            >
              {
                {
                  manual: "Manual entry",
                  jira: "Jira",
                  sharepoint: "SharePoint Lists",
                  bugzilla: "Bugzilla",
                }[s]
              }
            </button>
          ))}
        </div>
        {source !== "manual" && (
          <div className="import">
            <label>
              Issue or list item ID
              <input value={key} onChange={(e) => setKey(e.target.value)} />
            </label>
            <button
              disabled={!key || busy}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  setT(await api<Ticket>("import", { source, key }));
                } catch (e) {
                  setError(message(e));
                } finally {
                  setBusy(false);
                }
              }}
            >
              Import report
            </button>
          </div>
        )}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              const r = await api<Run>("runs", t);
              await refresh();
              go("run/" + r.id);
            } catch (e) {
              setError(message(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <div className="fields">
            {fields.map(([k, l, m]) => (
              <label
                key={k}
                className={
                  ["title", "description", "steps", "stack"].includes(k)
                    ? "wide"
                    : ""
                }
              >
                {l}
                {m ? (
                  <textarea
                    rows={k === "description" ? 4 : 3}
                    value={t[k]}
                    onChange={(e) => set(k, e.target.value)}
                  />
                ) : (
                  <input
                    required={k === "title"}
                    value={t[k]}
                    onChange={(e) => set(k, e.target.value)}
                  />
                )}
              </label>
            ))}
            <label>
              Issue type
              <select
                value={t.kind}
                onChange={(e) => set("kind", e.target.value)}
              >
                <option value="auto">Detect from report</option>
                <option value="frontend">Frontend</option>
                <option value="other">Other</option>
              </select>
            </label>
          </div>
          {error && <p role="alert">{error}</p>}
          <footer>
            <button type="button" onClick={() => go("inbox")}>
              Cancel
            </button>
            <button
              className="primary"
              disabled={busy || (source !== "manual" && t.source !== source)}
            >
              Save issue
            </button>
          </footer>
        </form>
      </div>
    </>
  );
}
