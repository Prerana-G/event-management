export type Ticket = {
  title: string;
  description: string;
  steps: string;
  expected: string;
  actual: string;
  version: string;
  stack: string;
  repository: string;
  kind: string;
  source: string;
  key: string;
};
export type Repo = {
  id: string;
  name: string;
  location: string;
  mappings: string[];
  reasons?: string[];
};
export type Check = {
  phase: string;
  check: string;
  outcome: string;
  exit_code?: number | null;
  argv?: string[];
  detail?: string;
  observed?: string;
  expected?: string;
  log?: string;
  trace?: string;
  screenshot?: string;
  services?: { argv: string[]; log: string }[];
};
export type Result = {
  checks?: Check[];
  assertion?: string;
  coverage_gap?: string;
  changed?: string[];
  patch?: string;
  diagnosis?: { file: string; function: string; cause: string; change: string };
  required?: string[];
};
export type Run = {
  id: string;
  created: string;
  status: string;
  ticket: Ticket;
  result: Result;
  reason?: string;
  base?: string;
  repository?: Repo;
  reasons?: string[];
  candidates?: Repo[];
  attempt?: number;
};
export type EventRow = {
  time: string;
  stage: string;
  message: string;
  detail?: string;
  event_type?: string;
};
export type Catalog = { repositories: Repo[]; workspaces: string[] };
export const empty: Ticket = {
  title: "",
  description: "",
  steps: "",
  expected: "",
  actual: "",
  version: "",
  stack: "",
  repository: "",
  kind: "auto",
  source: "manual",
  key: "",
};
export function group(status: string) {
  if (["Inbox", "Choose repository"].includes(status)) return "Open";
  if (status === "Ready for engineer review") return "Ready for review";
  if (
    [
      "Blocked",
      "Interrupted",
      "Verification failed",
      "Could not reproduce",
    ].includes(status)
  )
    return "Needs attention";
  return "Investigating";
}
export function filterRuns(runs: Run[], filter: string, query: string) {
  const q = query.trim().toLowerCase();
  return runs.filter(
    (r) =>
      (filter === "All issues" || group(r.status) === filter) &&
      [r.ticket.title, r.ticket.key, r.id, r.repository?.name].some((v) =>
        v?.toLowerCase().includes(q),
      ),
  );
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const value = await res.json();
  if (!res.ok)
    throw new Error(
      typeof value.detail === "string"
        ? value.detail
        : JSON.stringify(value.detail),
    );
  return value;
}
export function artifacts(id: string, path: string) {
  return (
    "/api/runs/" +
    id +
    "/artifacts/" +
    path.split("/").map(encodeURIComponent).join("/")
  );
}
export const shortId = (r: Run) =>
  r.ticket.key || r.id.slice(0, 8).toUpperCase();
export const date = (value: string) =>
  new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
