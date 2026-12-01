import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import type { ViteDevServer } from "vite";
import { empty } from "../src/data.ts";

let server: ViteDevServer;
before(async () => {
  server = await createServer({
    configFile: false,
    server: { middlewareMode: true, ws: false, hmr: false, watch: null },
  });
});
after(async () => server?.close());

async function view(name: string, props: object) {
  const module = await server.ssrLoadModule(`/src/${name}.tsx`);
  return renderToStaticMarkup(createElement(module.default, props));
}

test("inbox offers investigation for an unstarted report", async () => {
  const html = await view("Inbox", {
    runs: [{ id: "12345678", status: "Inbox", created: "2026-01-01", ticket: { ...empty, title: "Incorrect ticket total" }, result: {} }],
    start: async () => {},
  });
  assert.match(html, /Incorrect ticket total/);
  assert.match(html, /Investigate →/);
  assert.match(html, /#run\/12345678/);
});

test("manual intake includes the evidence fields and tracker import choices", async () => {
  const html = await view("Intake", { refresh: async () => {} });
  for (const label of ["Reproduction steps", "Expected behavior", "Actual behavior", "Stack trace", "SharePoint Lists", "Jira", "Bugzilla"]) {
    assert.ok(html.includes(label), label);
  }
  assert.match(html, /Save issue/);
});

test("catalog shows the registered project and its tracker mappings", async () => {
  const html = await view("Repositories", {
    catalog: { workspaces: [], repositories: [{ id: "1", name: "example", location: "/work/example", mappings: ["APP-"] }] },
    refresh: async () => {},
  });
  assert.match(html, /\/work\/example/);
  assert.match(html, /APP-/);
});
