import { useState } from "react";
import { api } from "./data";
import type { Catalog } from "./data";
import { Label, message } from "./ui";

export default function Repositories({
  catalog,
  refresh,
}: {
  catalog: Catalog;
  refresh: () => Promise<void>;
}) {
  const [type, setType] = useState("repositories"),
    [location, setLocation] = useState(""),
    [mapping, setMapping] = useState(""),
    [error, setError] = useState("");
  return (
    <>
      <Label>Workspace settings</Label>
      <h1>Repositories</h1>
      <div className="panel">
        <h2>Register a project</h2>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setError("");
            try {
              await api("catalog/" + type, {
                location,
                mappings: mapping
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean),
              });
              setLocation("");
              setMapping("");
              await refresh();
            } catch (e) {
              setError(message(e));
            }
          }}
        >
          <div className="fields">
            <label>
              Location type
              <select value={type} onChange={(e) => setType(e.target.value)}>
                <option value="repositories">Git repository</option>
                <option value="workspaces">Workspace folder</option>
              </select>
            </label>
            <label>
              {type === "repositories"
                ? "Local path or remote Git URL"
                : "Workspace path"}
              <input
                required
                value={location}
                onChange={(e) => setLocation(e.target.value)}
              />
            </label>
            {type === "repositories" && (
              <label className="wide">
                Tracker mappings or project aliases (comma-separated)
                <input
                  value={mapping}
                  onChange={(e) => setMapping(e.target.value)}
                />
              </label>
            )}
          </div>
          {error && <p role="alert">{error}</p>}
          <footer>
            <button className="primary">Register location</button>
          </footer>
        </form>
      </div>
      {catalog.workspaces.length > 0 && (
        <div className="panel">
          <h2>Workspace folders</h2>
          {catalog.workspaces.map((w) => (
            <p key={w}>
              <code>{w}</code>
            </p>
          ))}
        </div>
      )}
      <div className="panel">
        <h2>
          Registered repositories <em>{catalog.repositories.length}</em>
        </h2>
        {catalog.repositories.map((r) => (
          <div className="repo" key={r.id}>
            <strong>{r.name}</strong>
            <code>{r.location}</code>
            {r.mappings.length > 0 && <span>{r.mappings.join(", ")}</span>}
          </div>
        ))}
        {!catalog.repositories.length && (
          <p>Register a repository or a folder containing Git projects.</p>
        )}
      </div>
    </>
  );
}
