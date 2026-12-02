# Defect Workbench

A standalone local portal for Agentic Bug Resolution. An engineer selects a register entry, watches Chrome reproduce the defect, then asks the workbench to prepare and verify a patch in a separate local copy. The engineer reviews the diff and evidence; the workbench never merges a fix. No Codex desktop window or browser extension is needed for the presentation.

## Start the demo

Start with the [fresh-clone setup and sample register](../README.md). The commands below assume that setup is complete. They work in a terminal, including a VS Code integrated terminal.

**1. Start the mock application.** Run the console using the checkout specified in the root README and leave its terminal running. Check that [Requests](http://127.0.0.1:8765/requests) opens. Investigation expects the clean, pinned `v1.2.0` demo build; neither investigation nor verification starts or stops your console.

**2. Start the workbench.** In the workbench directory, launch the sample as described in the root README, or configure a live register (below) and run `make run`. The default planner uses the Codex CLI with your own approved ChatGPT workspace sign-in. Check with `codex login status`; an API key and `.env` are not needed. Restart the workbench after changing register settings.

**3. Open the register and investigate.** Visit [the workbench](http://127.0.0.1:8787). The sample does not need Microsoft sign-in. In live SharePoint mode, click **Sign in to SharePoint** when prompted and complete sign-in and MFA in the separate Chrome window. It closes automatically and the defect list loads. If your session is still valid, you go straight to the list.

Select the report you want to check and click **Investigate defect**. A separate Chrome window opens on the local app. The workbench plans from the selected report and what it sees, including screenshots. An engineer’s click authorizes that report version; if someone edits the row between viewing and starting, reload and review it. Reading the register never triggers model calls.

**4. Prepare and verify the fix.** On a **Reproduced** run, click **Prepare and verify fix**. The workbench replays the saved scenario, proposes source edits in an isolated copy, runs the application tests and repeats the same check on the candidate. UI repairs require rebuilding the frontend. If it cannot establish a failure before and the expected behavior after, it stops without offering Apply. Investigate again to upgrade older runs with no replayable scenario.

When the panel says **Verified — ready for review**, inspect the cause, diff, before/after screenshots and the scenario and suite logs. For a visual issue, compare the screenshots yourself; a model’s screenshot comparison is evidence, not design authority. Verification does not change your checkout.

**5. Apply changes (optional).** Under **Apply to a local branch**, choose a **Target branch** and review the destination folder. The dropdown lists existing local branches only. **Refresh branches** picks up branches you created in Git. Selecting a branch does not change anything.

On **Apply changes**, the workbench uses that branch’s existing checkout, or switches the configured checkout to it if it is clean and safe to switch. It never automatically stashes your work. If the selected branch has a different commit, the files being patched must still match the verified baseline in that commit. Verification was run on the original build, so test the result on your branch before committing. The changes are left **unstaged** in the displayed folder. Each verified repair is applied only once. Leave it unapplied for repeated demos on the original baseline.

Stop a server you started with **Ctrl+C** in its own terminal.

**Optional legacy direct API mode:** `DEFECT_PLANNER=api` with an approved, funded API key retains the earlier dropdown filter investigation only. Use the default signed-in CLI for visual investigation and the general repair flow. No `.env` is needed.

**Data sent on your click:** Only run reports and application data approved for your work model. Investigating sends the selected report and rendered local app evidence, including screenshots; preparing a fix also sends relevant local mock source files. No workbook-wide approval files, personal browser profile, or SharePoint credentials are passed to the model. Ticket IDs do not confer permissions or select code paths.

## Register and evidence

- **SharePoint Online (live).** Open your team's **Defect Register.xlsx** in Excel for the web. Set `DEFECT_SHAREPOINT_WORKBOOK_URL` in your terminal to its full address (in single quotes), then run `make run`. Use the HTTPS `Doc.aspx?sourcedoc=…` address from the browser, not a shortened **Copy link** URL. Each teammate uses their own account with permission to read and download the workbook. The workbench keeps its dedicated Chrome profile under the private, ignored `.local/` folder; never share or commit it. After a restart, an existing valid Microsoft session is reused. If it expires, reconnect from the register panel. `make connect-sharepoint` remains an optional terminal alternative.
- **Reload register** fetches the latest saved online file and rereads its named **Defects** table. Starting an investigation also fetches the file again. Only the status of an explicitly started sign-in is polled, not the workbook. There is no local-snapshot fallback or need to leave Excel open. A newly added defect appears in the selector; reloading doesn't automatically switch the selected defect or update evidence from a past run.
- **Local workbook:** To use your own offline register, set `DEFECT_REGISTER_PATH` to the full path to an Excel file with the **Defects** table, and run `make run-offline`. The normal `make run` does not silently fall back to a downloaded workbook.
- **Live Microsoft Graph:** set `DEFECT_GRAPH_DRIVE_ID`, `DEFECT_GRAPH_ITEM_ID`, and a valid approved read token in `DEFECT_GRAPH_TOKEN`. Leave `DEFECT_REGISTER_PATH` unset. The reader only downloads the configured item; it does not implement interactive sign-in or token renewal. Do not put access tokens in source control or the workbook.
- The reader expects a named Excel table **Defects** with seven columns: Defect ID, Application, Reported Environment, Title, Steps to Reproduce, Expected Result, Actual Result. A missing workbook, duplicate ID or unsupported source produces an explicit error. A run rereads the register at start.
- Each run saves its input row, activity, browser evidence and (when available) replayable scenario under `.runs/<id>/`. Each repair attempt has a separate `repair-<id>/` folder. These private local artifacts are not uploaded to the tracker. Retain only as needed.

## What the agent can and cannot do

The configured profile is **Service Request Console / Local**. Any register ID can be investigated for this application. A different app needs its own source, browser permissions and trusted test commands; the report cannot pick its own URL, repository or commands. The model does not operate your everyday Chrome session.

The runner acts on supported visible controls on the local request screen and inspects what the page renders. It can compare filtered data or examine actual screenshots and layout. A grounded mismatch is **Reproduced**; seeing the expected result instead is **Not reproduced**. Missing evidence, unsupported actions, ambiguous expectations, or setup errors are **Needs input**. It does not run arbitrary scripts from a report, test security exploits, visit third-party sites, or write to the tracker.

The repair scope includes approved tracked application source (including frontend and backend), not tests, dependencies, secrets or machine configuration. The engineer must explicitly apply a verified patch to the selected local branch. The workbench will not create or fetch branches, commit, merge, deploy or change the workbook. Run the portal on loopback only.

## Verify or rehearse

```sh
make test                                # Offline unit / contract checks
DEFECT_BROWSER_TEST=1 make test           # Also exercise Chrome on the running mock
.venv/bin/python tools/browser_smoke.py --live --defect YOUR-DEFECT-ID  # Replace with an ID in your register
.venv/bin/python tools/browser_smoke.py --live --defect YOUR-DEFECT-ID --repair  # Reproduce, prepare, test and replay
.venv/bin/python tools/apply_smoke.py     # Exercise Apply in Chrome against a temporary clone, using saved verified rehearsal evidence
```

The smoke test uses a temporary loopback port; its evidence is stored separately under `.local/browser-smoke/`. Running the Python script directly reads your shell environment, not `.env`; no key is needed for the default mode. A test-double run is **not** proof of a live model call. The ordinary portal never substitutes a recorded plan if live planning fails.

**Troubleshooting:** If the mock preflight fails, check [health](http://127.0.0.1:8765/api/health), the clean tag, and the directory used to start the mock. For Codex, check the CLI's ChatGPT sign-in and your work workspace's access and usage limits. For explicit API mode, check API project permissions, model availability and quota. Restart the workbench after changing launch settings. An address-in-use error means another process is already listening; do not kill an unidentified process.
