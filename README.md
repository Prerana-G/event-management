# Agentic Bug Resolution

Pick a defect from an Excel register, watch Chrome reproduce it in a local application, and review a proposed fix with before-and-after evidence. Nothing is applied until an engineer chooses a local branch and clicks **Apply changes**. Staging and committing are up to the engineer.

| Folder | What it contains |
| --- | --- |
| [defect-workbench](defect-workbench/) | The portal, register reader, browser runner, Codex integration, and repair verification. |
| [service-request-console](service-request-console/) | The mock FastAPI/React application, with synthetic requests and a reproducible filter bug. This tracked folder is the **template**, not the running checkout. |

For the team demo, use the existing SharePoint register: finish **step 1**, start the console in **step 2**, then follow [Use your team's live SharePoint workbook](#use-your-teams-live-sharepoint-workbook-instead) for terminal 2. If you want a quick rehearsal first, use the sample below. Neither route needs an API key.

## First run with the sample register

Use **macOS** for the complete demo. Repair verification uses the macOS sandbox and **Homebrew Python 3.12** (`brew install python@3.12`). You also need recent Git, Make, Node.js **20.19+ on 20.x or 22.12+**, npm, Google Chrome, and a compatible Codex CLI signed in to a workspace that permits model requests. The demo register is local; the model still needs network access. Do not disable sandboxing if verification reports an unsupported setup.

**1. Clone this branch and set up once.** Run these commands in a terminal:

```sh
git clone --single-branch --branch feature/ai-challenge-2026 https://github.com/Prerana-G/event-management.git ai-challenge-2026
cd ai-challenge-2026
make -C defect-workbench demo-setup
codex login status
```

If Codex is not signed in, run `codex login`, choose your approved workspace, then check the status again. You don't need a Codex desktop window or a browser extension. Setup installs dependencies, builds the mock, generates the sample workbook, and prepares a **separate local Git checkout** at `defect-workbench/.local/demo/service-request-console`. This gives the mock its own branches and release tag without touching the branch you cloned.

**2. Start the two services.** Open the cloned folder in your editor. From the clone's root, leave each command running in its own terminal:

| Terminal | Command | Open |
| --- | --- | --- |
| 1 — mock console | `make -C defect-workbench console` | [Requests](http://127.0.0.1:8765/requests) |
| 2 — workbench with the sample register | `make -C defect-workbench run-offline` | [Defect Workbench](http://127.0.0.1:8787) |

**3. Try the sample defect.** In the workbench, select **DEMO-001** and click **Investigate defect**. The report says that selecting **Finance** and **Maya** still shows Leo’s requests. Watch the separate Chrome window and check the evidence. If the defect is reproduced, click **Prepare and verify fix**. Review the diff, tests and screenshots; an unverified fix cannot be applied.

**4. Try Apply without changing your shared clone.** Optionally create a local review branch from the prepared mock baseline:

```sh
git -C defect-workbench/.local/demo/service-request-console branch review/demo-001 v1.2.0
```

Click **Refresh branches**, select `review/demo-001`, and click **Apply changes**. Inspect the unstaged edits in `defect-workbench/.local/demo/service-request-console`, or run `git -C defect-workbench/.local/demo/service-request-console diff`. For a repeatable presentation, leave the patch unapplied or use a separate review worktree; investigation expects a clean baseline. Stop each server with **Ctrl+C** in its own terminal.

## Use your team's live SharePoint workbook instead

Use an Excel **table** named `Defects` in a workbook named `Defect Register.xlsx`. Its required column headers are **Defect ID**, **Application**, **Reported Environment**, **Title**, **Steps to Reproduce**, **Expected Result**, and **Actual Result**. Use `Service Request Console` and `Local` for this demo. You can use the generated sample workbook as a starting template.

Stop the sample workbench (terminal 2), leave the mock running, and in that same terminal run:

```sh
export DEFECT_SHAREPOINT_WORKBOOK_URL='paste-your-Excel-for-the-web-address-here'
make -C defect-workbench run
```

Use the address bar URL of the **open workbook**, not a shortened sharing link. Click **Sign in to SharePoint** if prompted, using your own account with read access. **Reload register** reads the saved online table. The live reader does not silently fall back to the sample. Keep URLs, tokens, sign-in profiles, real workbooks, and run evidence out of Git.

## Checks and common first-run issues

- **Check the setup:** from the clone root, run `make -C defect-workbench/.local/demo/service-request-console test` and `make -C defect-workbench test`. With this clone's mock running, `DEFECT_BROWSER_TEST=1 make -C defect-workbench test` also exercises Chrome.
- **Wrong build or port already in use:** open [mock health](http://127.0.0.1:8765/api/health). The workbench expects version `1.2.0` **from the prepared checkout**. Stop your own previous demo servers before starting this copy; running the template's server is not equivalent.
- **The register loads but investigation stops:** the workbook and model have separate sign-ins. Check `codex login status`, workspace access, CLI compatibility and model usage limits. Reading the sample alone doesn't call a model.
- **Privacy:** investigating sends the selected report and local browser evidence to your configured model. Preparing a fix also sends relevant mock source. Use only data approved for that workspace. No real workbook, account, browser session, or previous run evidence is included.

See the [workbench guide](defect-workbench/README.md) for supported actions, verification limits, and additional register options.
