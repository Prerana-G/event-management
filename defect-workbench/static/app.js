(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const labels = { running: 'Running', reproduced: 'Reproduced', not_reproduced: 'Not reproduced', needs_input: 'Needs input' };
  const repairLabels = { running: 'Verifying fix', verified: 'Verified — ready for review', needs_input: 'Needs input' };
  const active = { defects: [], run: null, timer: null, epoch: 0, loading: false, connecting: false, starting: false, startingRepair: false, checkingRepair: false };
  const signInRequired = 'sharepoint_sign_in_required';
  const signInPending = 'sharepoint_connecting';
  let restoreDefect = null;
  let versions = {};
  let application = null;
  const running = r => r?.status === 'running' || r?.repair?.status === 'running';
  const busy = () => active.starting || active.startingRepair || active.checkingRepair || application?.sending || running(active.run);
  const savedKey = 'defect-workbench/current-run';
  const branchKey = 'defect-workbench/apply-branch';
  const selected = () => active.defects.find(d => String(d.id) === el('defects').value);
  const fill = (id, value) => { el(id).textContent = value; };
  const show = (id, visible) => { el(id).hidden = !visible; };
  const reportText = value => Array.isArray(value) ? value.join('\n') : String(value ?? '').trim();
  const note = (id, message = '') => { fill(id, message); show(id, Boolean(message)); };
  function session(value, key = savedKey) {
    try {
      if (value === undefined) return JSON.parse(sessionStorage.getItem(key));
      if (value === null) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, JSON.stringify(value));
    } catch { /* Storage is optional (e.g. private browsing). */ }
    return null;
  }
  async function api(path, options = {}, timeoutMs = 15000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(path, { cache: 'no-store', ...options, signal: controller.signal });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) {
        const error = new Error(typeof data?.detail === 'string' ? data.detail : 'The workbench could not read the response.');
        error.status = res.status;
        error.code = data?.code;
        throw error;
      }
      return data;
    } finally { clearTimeout(timer); }
  }
  function controls() {
    const locked = active.loading || active.connecting || busy();
    const reproduced = active.run?.status === 'reproduced';
    el('defects').disabled = locked || !active.defects.length;
    el('reload').disabled = locked;
    el('investigate').disabled = locked || !selected();
    el('investigate').classList.toggle('secondary', reproduced);
    fill('action-label', active.starting ? 'Starting investigation…' : active.run?.status === 'running' ? 'Investigation in progress' : active.run ? 'Investigate again' : 'Investigate defect');
    show('prepare-fix', reproduced && !active.run.repair);
    show('retry-fix', reproduced && active.run.repair?.status === 'needs_input');
    el('prepare-fix').disabled = el('retry-fix').disabled = locked;
  }
  function drawBrief() {
    const d = selected();
    show('brief', !!d); show('brief-empty', !d); show('defect-id', !!d);
    if (d) {
      fill('defect-id', d.id); fill('defect-title', d.title || 'Untitled defect');
      for (const field of ['application', 'environment', 'steps', 'expected', 'actual']) {
        fill(field, reportText(d[field]) || 'Not provided');
      }
    }
    controls();
  }
  function localEvidence(value) {
    if (!value) return null;
    try {
      const url = new URL(value, location.origin);
      return url.origin === location.origin && ['http:', 'https:'].includes(url.protocol) ? url.href : null;
    } catch { return null; }
  }
  function drawEvents(id, events = []) {
    el(id).replaceChildren(...events.map(event => {
      const li = document.createElement('li');
      const date = new Date(event.at);
      if (event.at && !Number.isNaN(date.getTime())) {
        const time = document.createElement('time');
        time.dateTime = date.toISOString(); time.textContent = date.toLocaleTimeString();
        li.append(time);
      }
      li.append(document.createTextNode(String(event.message ?? ''))); return li;
    }));
  }
  function evidence(id, value, imageId) {
    const url = localEvidence(value), link = el(id), img = imageId && el(imageId);
    if (url && link.href !== url) {
      link.href = url;
      if (img) { img.hidden = false; img.src = url; }
    } else if (!url) { link.removeAttribute('href'); if (img) img.removeAttribute('src'); }
    show(id, !!url);
  }
  function pickedBranch(a) {
    return a?.catalog?.branches.find(b => b.branch === a.choice?.branch && b.targetToken === a.choice.targetToken);
  }
  function rememberBranch(a, branch) {
    a.choice = { path: a.path, branch: branch?.branch || '', targetToken: branch?.targetToken || '' };
    session(a.choice, branchKey);
  }
  function setBranchOptions(a, catalog) {
    a.catalog = catalog;
    if (!a.choice) rememberBranch(a, catalog.branches.find(b => b.branch === catalog.currentBranch));
    const selectedBranch = pickedBranch(a);
    if (!selectedBranch && a.choice.branch) {
      a.error = [a.error, 'The previous branch selection is no longer current. Choose a branch to continue.'].filter(Boolean).join(' ');
      rememberBranch(a, null);
    }
    const selector = el('apply-branch');
    selector.replaceChildren(new Option(catalog.branches.length ? 'Choose a local branch' : 'No local branches', ''),
      ...catalog.branches.map(b => new Option(b.branch + (b.mode === 'current' ? ' (current)' : '') +
        (b.reason ? ' — unavailable' : ''), b.branch)));
    selector.options[0].disabled = true;
    selector.value = selectedBranch?.branch || '';
  }
  function drawApply(run) {
    const verified = run?.status === 'reproduced' && run.repair?.status === 'verified' && !!run.repair.attemptId;
    show('apply-panel', verified);
    if (!verified) { application = null; return; }
    const path = '/api/runs/' + encodeURIComponent(run.id) + '/repair/' + encodeURIComponent(run.repair.attemptId);
    const receipt = run.repair.applied;
    if (application?.path !== path) {
      const saved = session(undefined, branchKey);
      application = { path, catalog: null, choice: saved?.path === path ? saved : null, loading: false, sending: false, error: '' };
      if (!receipt) loadTarget(application);
    }
    const a = application, target = receipt || pickedBranch(a);
    show('branch-picker', !receipt && !!a.catalog);
    el('apply-branch').disabled = a.sending || a.loading || !a.catalog?.branches.length;
    show('apply-target', !!target); fill('apply-repo', target?.repo || '');
    show('receipt-branch', !!receipt); fill('applied-branch', receipt?.branch || '');
    fill('apply-changes', receipt ? 'Applied' : a.sending ? 'Applying…' : 'Apply changes');
    el('apply-changes').disabled = !!receipt || !target || !!target.reason || a.sending || a.loading;
    const hints = { current: 'Apply here without switching branches.', linked: 'Apply in this branch’s existing checkout. Your current checkout stays unchanged.',
      switch: 'Apply will switch this checkout to the selected branch first.' };
    fill('apply-hint', receipt ? 'The changes were applied unstaged to this checkout.' :
      a.loading ? 'Reading local branches…' : target ? target.reason || (hints[target.mode] + ' Nothing is staged or committed.') :
      a.catalog?.branches.length ? 'Select the branch where you want the unstaged changes.' :
      a.catalog ? 'No local branches are available.' : '');
    note('apply-warning', !receipt && target && !target.reason && run.baselineRevision && !target.revision.startsWith(run.baselineRevision)
      ? 'This branch is at a different commit. The fix was verified on ' + run.baselineRevision.slice(0, 12) + ', not on this branch.' : '');
    note('apply-error', receipt ? '' : a.error);
    show('refresh-target', !receipt); el('refresh-target').disabled = a.loading || a.sending;
  }
  async function loadTarget(a, reason = '', checkReceipt = false) {
    a.loading = true; a.error = reason;
    drawApply(active.run);
    try {
      if (checkReceipt) {
        const r = active.run, current = await api('/api/runs/' + encodeURIComponent(r.id));
        if (a !== application) return;
        if (!validRun(current, r.defectId) || current.id !== r.id || current.repair?.attemptId !== r.repair.attemptId) {
          throw new Error('This review has changed. Reload the page to check its status.');
        }
        accept(current);
        if (current.repair.applied || a !== application) return;
      }
      const catalog = await api(a.path + '/apply-target');
      if (a !== application) return;
      if (!Array.isArray(catalog.branches) || !/^[a-f0-9]{64}$/.test(catalog.patchSha256) ||
          !catalog.branches.every(b => b && typeof b.branch === 'string' && b.branch && typeof b.repo === 'string' && b.repo &&
            typeof b.reason === 'string' && ['current', 'switch', 'linked'].includes(b.mode) &&
            /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(b.revision) && /^[a-f0-9]{64}$/.test(b.targetToken))) {
        throw new Error('The local branches or verified diff could not be identified.');
      }
      setBranchOptions(a, catalog);
    } catch (error) { a.catalog = null; a.error = [reason, error.message].filter(Boolean).join(' '); }
    finally { a.loading = false; if (a === application) drawApply(active.run); }
  }
  async function applyChanges() {
    const a = application, r = active.run;
    const target = pickedBranch(a);
    if (!target || target.reason || busy() || a.loading || r?.repair?.status !== 'verified' || r.repair.applied) return;
    const { branch, revision, targetToken } = target, { patchSha256 } = a.catalog;
    a.sending = true; a.error = ''; drawApply(r); controls();
    try {
      const run = await api(a.path + '/apply', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ branch, revision, patchSha256, targetToken }) });
      if (!validRun(run, r.defectId) || run.id !== r.id || run.repair?.attemptId !== r.repair.attemptId || !run.repair.applied) {
        throw new Error('The application of the patch could not be confirmed.');
      }
      if (a === application) accept(run);
    } catch (error) {
      if (a !== application) return;
      // The response may have been lost after the write. Read the receipt; never retry the POST.
      await loadTarget(a, error.message, true);
    } finally { a.sending = false; if (a === application) { drawApply(active.run); controls(); } }
  }
  function drawRepair(r) {
    const repair = r?.repair;
    drawApply(r);
    show('repair', r?.status === 'reproduced' && (!!repair || active.startingRepair || active.checkingRepair));
    if (el('repair').hidden) return;
    fill('repair-status', active.startingRepair ? 'Starting…' : active.checkingRepair ? 'Checking status…' : (repairLabels[repair?.status] || 'Unknown status'));
    el('repair-status').dataset.state = active.startingRepair || active.checkingRepair ? 'running' : repair?.status || '';
    drawEvents('repair-events', repair?.events);
    show('repair-observation-box', !!repair?.observation);
    fill('repair-observation', repair?.observation || '');
    const verified = repair?.status === 'verified', stopped = repair?.status === 'needs_input';
    const testLabels = { red: 'Original scenario', green: 'Patched scenario', suite: 'Application tests' };
    const checks = Object.keys(testLabels).filter(key => repair?.tests?.[key] || localEvidence(repair?.testLogUrls?.[key]));
    show('review', (verified || stopped) && !!(repair.cause || checks.length || repair.patchUrl || repair.checkoutPath));
    show('replay', verified);
    if (el('review').hidden) return;
    show('cause-details', !!repair.cause); fill('repair-cause', repair.cause || '');
    note('repair-location', repair.file ? [repair.file, repair.line].filter(Boolean).join(':') : '');
    show('test-details', !!checks.length);
    el('test-evidence').replaceChildren();
    for (const key of checks) {
      const row = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = testLabels[key]; dd.textContent = repair.tests?.[key] || '';
      const url = localEvidence(repair.testLogUrls?.[key]);
      if (url) {
        const a = document.createElement('a');
        a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer';
        a.textContent = 'Open log ↗'; a.setAttribute('aria-label', testLabels[key] + ' log (opens in a new tab)');
        dd.append(a);
      }
      row.append(dt, dd); el('test-evidence').append(row);
    }
    evidence('patch', repair.patchUrl);
    fill('patch-label', verified ? 'View proposed diff' : 'Inspect unverified diff');
    show('checkout', !!repair.checkoutPath); fill('checkout-path', repair.checkoutPath || '');
    if (!verified) return;
    for (const side of ['before', 'after']) {
      const count = repair[side + 'Count'], wrong = repair[side + 'Incorrect'];
      const facts = [];
      if (Number.isInteger(count)) facts.push(count + (count === 1 ? ' row returned' : ' rows returned'));
      if (Number.isInteger(wrong)) facts.push(wrong + ' outside the selected filters');
      note(side + '-result', repair.verification?.[side] || facts.join(' · '));
    }
    evidence('before-evidence', repair.beforeScreenshotUrl || r.screenshotUrl, 'before-image');
    evidence('after-evidence', repair.afterScreenshotUrl, 'after-image');
  }
  function drawRun() {
    const r = active.run;
    show('run-empty', !r); show('run-content', !!r);
    fill('run-status', r ? (labels[r.status] || 'Unknown status') : 'Not started');
    el('run-status').dataset.state = r?.status || '';
    drawEvents('events', r?.events);
    show('events-empty', !r?.events?.length && r?.status === 'running');
    show('observation-box', !!r?.observation); fill('observation', r?.observation || '');
    show('suggestion-box', !!r?.suggestion); fill('design-suggestion', r?.suggestion || '');
    evidence('evidence', r?.screenshotUrl, 'screenshot');
    drawRepair(r); controls();
  }
  function resetRun() {
    active.epoch++; clearTimeout(active.timer); active.run = null;
    active.checkingRepair = false;
    note('connection'); note('action-error'); note('repair-error'); drawRun();
  }
  function validRun(run, defectId) {
    return run && typeof run.id === 'string' && run.id.length > 0 && String(run.defectId) === String(defectId) && Object.hasOwn(labels, run.status);
  }
  function accept(run) {
    active.run = run; session({ id: run.id, defectId: run.defectId });
    note('connection'); drawRun();
  }
  function schedulePoll(runId, defectId, delay) {
    const epoch = active.epoch;
    clearTimeout(active.timer);
    active.timer = setTimeout(async () => {
      try {
        const run = await api('/api/runs/' + encodeURIComponent(runId));
        if (epoch !== active.epoch) return;
        if (!validRun(run, defectId) || run.id !== runId) throw new Error('Unexpected run response.');
        if (active.checkingRepair && run.repair && (run.repair.status !== 'needs_input' || run.repair.attemptId !== active.run?.repair?.attemptId)) {
          note('action-error'); note('repair-error');
        } else if (active.checkingRepair) {
          note(run.repair ? 'repair-error' : 'action-error', 'No new repair was confirmed. You can try again.');
        }
        active.checkingRepair = false;
        accept(run);
        if (running(run)) schedulePoll(runId, defectId, 1000);
      } catch (error) {
        if (epoch !== active.epoch) return;
        if (error.status === 404) {
          session(null); resetRun(); note('connection', 'This investigation is no longer available. You can start a new one.'); return;
        }
        note('connection', 'Run updates are unavailable. Reconnecting without starting another investigation…');
        schedulePoll(runId, defectId, 3500);
      }
    }, delay);
  }
  function showSignIn(waiting, message = '') {
    show('register-picker', false); show('source-error', false); show('sharepoint-panel', true);
    fill('sharepoint-title', waiting ? 'Finish signing in to SharePoint' : 'Sign in to SharePoint to load the defect register');
    fill('sharepoint-note', message || (waiting
      ? 'Complete sign-in in the separate Chrome window. Your defects will load here automatically.'
      : 'A separate Chrome window will open for Microsoft sign-in.'));
    show('sharepoint-signin', !waiting);
  }
  function showRegisterError(message) {
    show('sharepoint-panel', false); show('register-picker', true);
    el('defects').replaceChildren(new Option('Register unavailable', ''));
    fill('source', 'Unable to load the register.'); fill('source-error-text', message); show('source-error', true);
  }
  async function followSignIn(openWindow) {
    if (active.connecting) return;
    active.connecting = true; controls(); showSignIn(true);
    if (openWindow) el('sharepoint-title').focus();
    const path = '/api/sharepoint/connect';
    try {
      const start = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' };
      let state = await api(path, openWindow ? start : {});
      while (state.status === 'connecting') {
        await new Promise(resolve => setTimeout(resolve, 1000));
        state = await api(path);
      }
      if (state.status === 'failed') {
        if (state.code === signInRequired) showSignIn(false, state.message);
        else showRegisterError(state.message || 'SharePoint could not load the register. Use Reload register to try again.');
        return;
      }
      if (!['connected', 'idle'].includes(state.status)) throw new Error('Unexpected sign-in status.');
    } catch (error) {
      if (error.code === signInRequired) showSignIn(false, error.message);
      else showRegisterError('Could not confirm the SharePoint connection. Use Reload register to check again. ' + error.message);
      return;
    } finally { active.connecting = false; controls(); }
    // Read after sign-in. Never automatically start another sign-in or investigation.
    const returnFocus = el('sharepoint-panel').contains(document.activeElement);
    await loadRegister();
    if (returnFocus && !el('defects').disabled) el('defects').focus();
  }
  function registerFailed(error) {
    restoreDefect = selected()?.id ?? restoreDefect;
    active.defects = []; resetRun(); drawBrief();
    if (error.code === signInPending || error.code === signInRequired) {
      el('defects').replaceChildren(new Option('Waiting for sign-in', ''));
      if (error.code === signInPending) followSignIn(false);
      else showSignIn(false);
    } else showRegisterError(error.message);
  }
  async function loadRegister() {
    if (active.loading || active.connecting || busy()) return;
    active.loading = true; controls(); show('register-picker', true); show('sharepoint-panel', false);
    show('source-error', false); el('register').setAttribute('aria-busy', 'true');
    const prior = selected()?.id ?? restoreDefect;
    fill('source', 'Reading the configured register…');
    try {
      const data = await api('/api/defects', {}, 35000);
      if (!Array.isArray(data.defects)) throw new Error('The response did not contain a defect list.');
      active.defects = data.defects;
      versions = data.versions || {};
      const saved = session();
      el('defects').replaceChildren(...data.defects.map(d => new Option(d.id + ' — ' + (d.title || 'Untitled defect'), d.id)));
      if (!data.defects.length) el('defects').add(new Option('No reported defects', ''));
      const wanted = prior ?? saved?.defectId;
      if (data.defects.some(d => String(d.id) === String(wanted))) el('defects').value = String(wanted);
      restoreDefect = null;
      fill('source', [data.source, data.defects.length + (data.defects.length === 1 ? ' defect' : ' defects')].filter(Boolean).join(' · '));
      if (active.run && String(active.run.defectId) !== String(selected()?.id)) resetRun();
      if (!active.run && saved?.id && selected() && String(saved.defectId) === String(selected().id)) {
        // Restore activity after a reload; the server is authoritative about its state.
        active.run = { id: saved.id, defectId: saved.defectId, status: 'running' };
        drawRun(); fill('run-status', 'Checking run…'); schedulePoll(saved.id, saved.defectId, 0);
      }
    } catch (error) {
      registerFailed(error);
    } finally {
      active.loading = false; el('register').setAttribute('aria-busy', 'false'); drawBrief();
    }
  }
  async function investigate() {
    const d = selected();
    if (!d || el('investigate').disabled) return;
    active.starting = true; resetRun(); controls();
    try {
      const run = await api('/api/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ defectId: d.id, reportVersion: versions[d.id] }) }, 35000);
      if (!validRun(run, d.id)) throw new Error('Unexpected run response.');
      accept(run);
      if (running(run)) schedulePoll(run.id, d.id, 600);
    } catch (error) {
      if (error.code === signInRequired || error.code === signInPending) {
        registerFailed(error);
        el(error.code === signInRequired ? 'sharepoint-signin' : 'sharepoint-title').focus();
      } else note('action-error', error.status && error.status < 500 ? error.message : 'Start could not be confirmed. No automatic retry was sent. ' + error.message);
    } finally { active.starting = false; controls(); }
  }
  async function prepareFix() {
    const r = active.run;
    if (busy() || active.loading || r?.status !== 'reproduced' || (r.repair && r.repair.status !== 'needs_input')) return;
    active.startingRepair = true; note('action-error'); note('repair-error'); drawRun();
    el('repair-title').focus();
    try {
      const run = await api('/api/runs/' + encodeURIComponent(r.id) + '/repair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (!validRun(run, r.defectId) || run.id !== r.id || !Object.hasOwn(repairLabels, run.repair?.status)) throw new Error('Unexpected repair response.');
      accept(run);
      if (running(run)) schedulePoll(run.id, run.defectId, 600);
    } catch (error) {
      const uncertain = !error.status || error.status >= 500;
      if (uncertain) {
        // The start may have succeeded even if the response was lost. Only retry the read.
        active.checkingRepair = true; schedulePoll(r.id, r.defectId, 0);
      }
      note(r.repair ? 'repair-error' : 'action-error', uncertain ? 'Repair start could not be confirmed. Checking the run without submitting another request.' : error.message);
    } finally { active.startingRepair = false; drawRun(); }
  }
  el('reload').addEventListener('click', loadRegister);
  el('sharepoint-signin').addEventListener('click', () => followSignIn(true));
  el('defects').addEventListener('change', () => { resetRun(); drawBrief(); });
  el('investigate').addEventListener('click', investigate);
  el('prepare-fix').addEventListener('click', prepareFix);
  el('retry-fix').addEventListener('click', prepareFix);
  el('apply-changes').addEventListener('click', applyChanges);
  el('apply-branch').addEventListener('change', () => {
    if (!application?.catalog || application.loading || busy()) return;
    const branch = application.catalog.branches.find(b => b.branch === el('apply-branch').value);
    rememberBranch(application, branch); application.error = ''; drawApply(active.run);
  });
  el('refresh-target').addEventListener('click', () => { if (application && !application.loading && !busy()) loadTarget(application, '', true); });
  for (const id of ['screenshot', 'before-image', 'after-image']) el(id).addEventListener('error', () => { el(id).hidden = true; });
  loadRegister();
})();
