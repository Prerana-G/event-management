import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./data";
import type { Catalog, Run } from "./data";
import { go, Label, Mark, message } from "./ui";
import Inbox from "./Inbox";
import Intake from "./Intake";
import Repositories from "./Repositories";
import Review from "./Review";
import "./style.css";
const screens = ["Issue inbox", "Repositories"];
function App() {
  const [route, setRoute] = useState(location.hash.slice(1) || "inbox");
  const [runs, setRuns] = useState<Run[]>([]),
    [catalog, setCatalog] = useState<Catalog>({
      repositories: [],
      workspaces: [],
    });
  const [error, setError] = useState(""),
    [connected, setConnected] = useState(false);
  const refresh = useCallback(async () => {
    try {
      const [r, c] = await Promise.all([
        api<Run[]>("runs"),
        api<Catalog>("catalog"),
      ]);
      setRuns(r);
      setCatalog(c);
      setConnected(true);
    } catch (e) {
      setError(message(e));
      setConnected(false);
    }
  }, []);
  useEffect(() => {
    const change = () => {
      setRoute(location.hash.slice(1) || "inbox");
      setError("");
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    void refresh();
    const timer = setInterval(refresh, 10000);
    return () => clearInterval(timer);
  }, [route, refresh]);
  const review = route.startsWith("run/"),
    repo = route === "repositories",
    create = route === "new";
  const heading = repo
    ? screens[1]
    : create
      ? "New issue"
      : review
        ? "Investigation"
        : screens[0];
  const start = async (id: string, repository_id?: string) => {
    const r = await api<Run>("runs/" + id + "/investigate", { repository_id });
    await refresh();
    go("run/" + r.id);
  };
  return (
    <div className="shell">
      <aside>
        <a href="#inbox" className="brand">
          <Mark />
          <span>
            Agentic
            <br />
            Bug Resolution
          </span>
        </a>
        <Label>Workspace</Label>
        <nav>
          {screens.map((s, i) => (
            <a
              key={s}
              href={i ? "#repositories" : "#inbox"}
              className={repo === Boolean(i) ? "current" : ""}
            >
              <span className="navIcon" aria-hidden="true">
                {i ? "⌘" : "▤"}
              </span>
              {s}
              {!i && <small>{runs.length}</small>}
            </a>
          ))}
        </nav>
        <div className="runtime">
          <span className={"light " + (connected ? "on" : "")} />
          <div>
            <strong>Codex CLI</strong>
            <small>
              {connected ? "Workbench online" : "Connecting to backend"}
            </small>
          </div>
        </div>
      </aside>
      <main>
        <header>
          <span>Engineering workspace</span>
          <b>/</b>
          {heading}
        </header>
        <section className="content">
          {error && (
            <div role="alert" className="error">
              {error}{" "}
              <button
                onClick={() => {
                  setError("");
                  void refresh();
                }}
              >
                Retry
              </button>
            </div>
          )}
          {repo ? (
            <Repositories catalog={catalog} refresh={refresh} />
          ) : create ? (
            <Intake refresh={refresh} />
          ) : review ? (
            <Review
              key={route}
              id={route.slice(4)}
              catalog={catalog}
              start={start}
              refresh={refresh}
            />
          ) : (
            <Inbox runs={runs} start={start} />
          )}
        </section>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
