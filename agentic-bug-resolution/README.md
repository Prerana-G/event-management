# Agentic Bug Resolution

A local engineering workbench for reproducing functional bugs and reviewing verified Git patches. FastAPI launches Codex CLI for code investigation and repair. A separate Python worker runs the saved reproduction, Playwright scenario, native tests, and build. React displays live CLI events and the evidence for each decision.

## Start from a fresh clone

The prototype’s native check runner uses macOS `sandbox-exec`. Install Git, Python 3.12 or newer, Node.js 24 or newer, npm, and any toolchains your target projects require. Use one backend process on a trusted developer workstation. The backend binds to loopback and uses the local developer’s repository access.

```sh
git clone --branch feature/agentic-bug-resolution https://github.com/Prerana-G/event-management.git
cd event-management/agentic-bug-resolution
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
npm --prefix frontend ci
cp -n config.example.json config.json
```

Install a current Codex CLI with support for `exec --json`, `--ephemeral`, `--ignore-user-config`, and `--ignore-rules`. If your organization already supplies it, use that executable on your PATH.

```sh
npm install -g @openai/codex
codex login
codex login status
codex exec --help
```

Start the backend from `agentic-bug-resolution/`.

```sh
.venv/bin/python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
```

In another terminal, from the same directory, start Vite.

```sh
npm --prefix frontend run dev
```

Open the [local workbench](http://127.0.0.1:5173). Vite proxies `/api` and its SSE stream to the backend. The [local API documentation](http://127.0.0.1:8000/docs) includes the request models.

## Register and investigate

1. Open **Repositories**. Register the absolute path to the event-management checkout. To discover multiple local projects, register a **Workspace folder**. Discovery includes Git checkouts up to three directory levels below the folder. You can also register a credential-free HTTPS or SSH Git URL. Git uses the configured credential helper or SSH agent for fetching.
2. Add optional tracker key prefixes or application aliases in **Tracker mappings**. A report can match a repository through its link, package name, component, stack path, reported error string, or mapping.
3. Choose **New issue**. Paste a report, add a title, and enter any known steps, expected and actual results, version, and stack trace. Choose **Frontend** to explicitly require a browser scenario. For an existing application in this repository, enter its release tag or `origin/main` to target that revision. An empty version uses the registered repository’s HEAD.
4. Save the issue and click **Investigate**. If multiple projects match, compare their reasons and select one. If none match, register a project and return to the issue to select it.
5. Follow **Timeline** for Codex commands and worker events. **Verification** separates the real-browser assertion, existing unit suite, new regression, build, and dependency setup. Expand a check to see its command, exit status or browser observation, and evidence downloads.
6. Review the diagnosis, files, and **Patch**. **Download patch** saves the complete Git diff, including added tests. To review it locally, create your own review branch or disposable worktree at the displayed base SHA and run the commands below. The engineer controls application and merging.

```sh
git apply --check /absolute/path/to/fix.patch
git apply /absolute/path/to/fix.patch
git diff
git status --short
```

### Repeat the event-management demonstration

From the prototype directory, with the backend and frontend running, execute the following command. It exports the committed application from `origin/main`, seeds a two-ticket pricing defect in a temporary copy, and creates a new repository containing only the defective snapshot. The original source and its solution history stay outside the repair checkout.

```sh
.venv/bin/python tests/demo_event_management.py .. --ref origin/main
```

Follow the printed review URL. If both the original and fixture are registered, select the printed temporary fixture path. The issue asks why two $45 tickets still display $45. Look for a $45 browser observation before repair and $90 after, plus independent native unit, regression, and build evidence. The demo script is specific to Nightlist. The runtime discovers commands and proposes repairs from each selected project.

## Tracker imports

Choose **New issue**, select the tracker, enter its issue or list item ID, and click **Import report**. Review and complete the fields before saving. Manual intake works with an empty configuration.

| Tracker | Configuration and read access |
| --- | --- |
| Jira Cloud | Set `jira.base_url`. Export `JIRA_EMAIL` and `JIRA_TOKEN` for basic authentication or use a bearer token without the email. The API reads `/rest/api/3/issue/{key}`, including rich-text descriptions and affected versions. |
| SharePoint Lists | Set the Microsoft Graph site and list IDs. Export a current `GRAPH_TOKEN` with read access to the list. Enter the numeric item ID. Mappings use internal column names. |
| Bugzilla | Set `bugzilla.base_url`. Export `BUGZILLA_API_KEY` for private bugs. The adapter reads the bug and its original report from the comments endpoint. |

Each adapter supports a `fields` map from ticket field to source field, including `steps`, `expected`, `actual`, `stack`, and `version`. Replace the example column IDs with your tracker’s fields. Export credentials in the backend environment. Keep Git credentials in the operating system’s Git helper or SSH agent.

## Execution and evidence

- Local checkouts contribute committed Git objects. The worker clones without local object sharing, resolves the reported revision, records its commit, and removes the repair clone’s remote. Remote projects are mirrored under the ignored run directory. Uncommitted local files and live databases are excluded. Revisions containing common tracked database, key, and private configuration files produce a blocked result.
- The planner runs `codex exec --cd <checkout> --sandbox read-only --json ... -`. The repairer uses `--sandbox workspace-write`. Both receive instructions through stdin using `asyncio.create_subprocess_exec`. The worker freezes the plan outside the repair checkout and checks its SHA-256 before each execution.
- Each execution phase gets a fresh checkout, temporary home and data directories, and new application ports. Public dependency setup can use the network. Native checks use macOS filesystem restrictions and loopback networking. The browser uses a fresh context and limits HTTP requests to the test services’ assigned ports. Register trusted projects that can run with disposable data.
- The baseline browser must observe the reported mismatch, or a native regression must fail with its expected assertion diagnostic. An unrelated failure or setup problem is **Blocked**. A passing original assertion is **Could not reproduce**. A browser failure alongside passing existing unit tests records a coverage gap.
- The repair clone receives the frozen new test where applicable. The worker stages the isolated changes, generates a binary-capable patch, applies it to a fresh checkout of the exact base, and reruns the frozen checks. A failed verification gets one additional repair attempt. **Ready for engineer review** requires the baseline failure, passing identical reproduction, passing required tests and build, and a nonempty patch.
- Every investigation is stored under `runs/<id>/`. Files include `ticket.json`, `metadata.json`, `results.json`, `events.jsonl`, `tests/plan.json`, `logs/`, `screenshots/`, `traces/`, and `patches/fix.patch`. JSON snapshots are atomically replaced. SSE reconnects using the last event offset. Restarting the backend preserves evidence and labels unfinished jobs **Interrupted**. **Investigate again** creates a new run linked to the original.
- To inspect a downloaded Playwright trace locally, run `.venv/bin/python -m playwright show-trace /absolute/path/to/trace.zip`.

## Configuration

`config.example.json` contains placeholders. The app writes catalog registrations to the ignored `config.json`. Use `ABR_CONFIG` and `ABR_RUNS` to select alternate files or directories. `worker_timeout` limits a Codex invocation in seconds. `check_timeout` limits each native command. Set `browser_channel` to `chrome` for locally installed Google Chrome or leave it empty for Playwright Chromium. On a managed network, use the approved proxy environment variables and optionally set `npm_registry` to a trusted HTTPS registry mirror for disposable dependency installation.

The prototype targets local functional investigations. Target projects need a working native test/build toolchain and a way to start any dependencies using temporary data. The current browser plan supports local navigation, clicks, text entry, selecting options, key presses, visible-element waits, and final text, value, count, visibility, or enabled assertions. Browser-only behavior can retain its Playwright regression with an explanation when no native regression can be isolated. Tracker tokens are supplied by the engineer and must be refreshed when they expire.

## Run the prototype checks

```sh
.venv/bin/python -m pytest -q
npm --prefix frontend test
npm --prefix frontend run build
```

The backend suite exercises discovery, review gates, retry limits, isolation, persistence, artifact access, and tracker HTTP contracts. Frontend tests cover inbox filtering, statuses, and artifact links. The demonstration exercises the real signed-in Codex worker and browser against the target project.
