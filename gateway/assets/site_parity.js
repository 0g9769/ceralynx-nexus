/* KERNEL+ Source Parity Atlas v4.2 — read-only, offline, fail-closed. */
'use strict';
(function (scope) {
  const SCHEMA = 'kernel-nexus-site-source-audit/v1';
  const STORAGE = 'kernel-nexus-source-parity-imports-v1';
  const MAX_FILE = 256 * 1024;
  const MAX_SITES = 50;
  const SEED = [{"assurance":{"authority":"NONE","dataMigrationVerified":false,"interpretation":"Candidate capabilities only; labels may be dynamic or incomplete.","newSiteParityVerified":false,"ownerApprovedRetirement":false,"runtimeTested":false,"sourceAuthenticated":false,"sourceReviewed":true},"codeSignals":[{"count":2,"evidenceLevel":"static-text-only","id":"code-local-storage","kind":"code-signal","line":28,"signal":"local-storage"},{"count":1,"evidenceLevel":"static-text-only","id":"code-clipboard","kind":"code-signal","line":37,"signal":"clipboard"},{"count":2,"evidenceLevel":"static-text-only","id":"code-download-export","kind":"code-signal","line":34,"signal":"download-export"},{"count":11,"evidenceLevel":"static-text-only","id":"code-event-listener","kind":"code-signal","line":32,"signal":"event-listener"}],"counts":{"byTag":{"a":2,"button":5,"form":1,"input":10,"select":5},"codeSignals":4,"externalScriptTags":0,"headings":6,"interactiveElements":23,"scriptTags":1},"fileName":"KERNEL_Site_Foundry_v0.1.html","mode":"static-read-only","nextGates":["authenticate original source and revision","map each feature to Nexus route and data model","run dual-browser interaction parity","reconcile local/imported data","complete independent on-device QA and rollback","obtain owner sign-off before retirement"],"policy":"ZERO_SPEND","schema":"kernel-nexus-site-source-audit/v1","sourceBytes":18685,"sourceId":"kernel-site-foundry-v0.1","sourceSha256":"99ab556570bf72bc245677461a42d65fd9fed4fa59862b72e34582e2419a44dd","title":"Site Foundry — KERNEL Operator","uiEvidence":[{"column":0,"dataAction":"","id":"ui-001","inputType":"","kind":"ui","label":"Skip to inventory","line":6,"linkType":"internal","tag":"a"},{"column":414,"dataAction":"","id":"ui-002","inputType":"","kind":"ui","label":"← Operator","line":7,"linkType":"external-or-unspecified","tag":"a"},{"column":463,"dataAction":"","id":"ui-003","inputType":"","kind":"ui","label":"export","line":7,"tag":"button"},{"column":550,"dataAction":"","id":"ui-004","inputType":"file","kind":"ui","label":"import","line":7,"tag":"input"},{"column":279,"dataAction":"","id":"ui-005","inputType":"search","kind":"ui","label":"Search surfaces","line":10,"tag":"input"},{"column":409,"dataAction":"","id":"ui-006","inputType":"","kind":"ui","label":"Filter platform","line":10,"tag":"select"},{"column":297,"dataAction":"","id":"ui-007","inputType":"","kind":"ui","label":"selected","line":11,"tag":"select"},{"column":364,"dataAction":"","id":"ui-008","inputType":"","kind":"ui","label":"compile","line":11,"tag":"button"},{"column":429,"dataAction":"","id":"ui-009","inputType":"","kind":"ui","label":"copy","line":11,"tag":"button"},{"column":477,"dataAction":"","id":"ui-010","inputType":"","kind":"ui","label":"packet-file","line":11,"tag":"button"},{"column":78,"dataAction":"","id":"ui-011","inputType":"","kind":"ui","label":"add","line":12,"tag":"form"},{"column":135,"dataAction":"","id":"ui-012","inputType":"","kind":"ui","label":"name","line":12,"tag":"input"},{"column":251,"dataAction":"","id":"ui-013","inputType":"","kind":"ui","label":"platform","line":12,"tag":"select"},{"column":406,"dataAction":"","id":"ui-014","inputType":"","kind":"ui","label":"evidence","line":12,"tag":"select"},{"column":682,"dataAction":"","id":"ui-015","inputType":"","kind":"ui","label":"ref","line":12,"tag":"input"},{"column":857,"dataAction":"","id":"ui-016","inputType":"","kind":"ui","label":"CS-REPO-KERNEL-OPERATOR","line":12,"tag":"input"},{"column":947,"dataAction":"","id":"ui-017","inputType":"","kind":"ui","label":"Add to local inventory","line":12,"tag":"button"},{"column":260,"dataAction":"","id":"ui-018","inputType":"number","kind":"ui","label":"1000","line":13,"tag":"input"},{"column":383,"dataAction":"","id":"ui-019","inputType":"number","kind":"ui","label":"0","line":13,"tag":"input"},{"column":500,"dataAction":"","id":"ui-020","inputType":"number","kind":"ui","label":"0","line":13,"tag":"input"},{"column":615,"dataAction":"","id":"ui-021","inputType":"","kind":"ui","label":"hasdb","line":13,"tag":"select"},{"column":748,"dataAction":"","id":"ui-022","inputType":"number","kind":"ui","label":"0","line":13,"tag":"input"},{"column":854,"dataAction":"","id":"ui-023","inputType":"number","kind":"ui","label":"0","line":13,"tag":"input"}]},{"assurance":{"authority":"NONE","dataMigrationVerified":false,"interpretation":"Candidate capabilities only; labels may be dynamic or incomplete.","newSiteParityVerified":false,"ownerApprovedRetirement":false,"runtimeTested":false,"sourceAuthenticated":false,"sourceReviewed":true},"codeSignals":[{"count":3,"evidenceLevel":"static-text-only","id":"code-local-storage","kind":"code-signal","line":103,"signal":"local-storage"},{"count":2,"evidenceLevel":"static-text-only","id":"code-download-export","kind":"code-signal","line":240,"signal":"download-export"},{"count":7,"evidenceLevel":"static-text-only","id":"code-event-listener","kind":"code-signal","line":490,"signal":"event-listener"}],"counts":{"byTag":{"a":2,"button":1},"codeSignals":3,"externalScriptTags":0,"headings":0,"interactiveElements":3,"scriptTags":1},"fileName":"KERNEL-plus-execution-control.html","mode":"static-read-only","nextGates":["authenticate original source and revision","map each feature to Nexus route and data model","run dual-browser interaction parity","reconcile local/imported data","complete independent on-device QA and rollback","obtain owner sign-off before retirement"],"policy":"ZERO_SPEND","schema":"kernel-nexus-site-source-audit/v1","sourceBytes":65124,"sourceId":"kernel-execution-control-v3","sourceSha256":"4b047430479109b141f7d3d15b5ce1ab2a024fdddd57a5e345ccf0241eaeee7c","title":"KERNEL+ Execution Control","uiEvidence":[{"column":6,"dataAction":"","id":"ui-001","inputType":"","kind":"ui","label":"skip","line":38,"linkType":"internal","tag":"a"},{"column":23,"dataAction":"","id":"ui-002","inputType":"","kind":"ui","label":"K","line":39,"linkType":"internal","tag":"a"},{"column":172,"dataAction":"","id":"ui-003","inputType":"","kind":"ui","label":"export","line":42,"tag":"button"}]}];
  let imported = [];
  const esc = value => String(value ?? '').replace(/[&<>"']/g, x => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
  const idOk = value => typeof value === 'string' && /^[a-z0-9][a-z0-9._:-]{2,119}$/i.test(value);
  const digestOk = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  const intOk = value => Number.isInteger(value) && value >= 0 && value <= 100000;
  const safeText = (value, max) => typeof value === 'string' && value.length <= max && !/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/.test(value);
  function check(obj) {
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) throw Error('Audit must be an object');
    if (obj.schema !== SCHEMA || obj.policy !== 'ZERO_SPEND' || obj.mode !== 'static-read-only') throw Error('Unsupported Site audit schema/policy/mode');
    if (!idOk(obj.sourceId) || !safeText(obj.fileName, 160) || !digestOk(obj.sourceSha256)) throw Error('Missing exact Site source identity');
    if (!intOk(obj.sourceBytes) || obj.sourceBytes === 0 || obj.sourceBytes > 2*1024*1024 || !safeText(obj.title, 200)) throw Error('Source metadata outside bounds');
    const a = obj.assurance;
    if (!a || a.authority !== 'NONE' || a.sourceAuthenticated !== false || a.runtimeTested !== false ||
        a.newSiteParityVerified !== false || a.dataMigrationVerified !== false || a.ownerApprovedRetirement !== false) throw Error('Source-only imports cannot confer authority or parity');
    if (!Array.isArray(obj.uiEvidence) || obj.uiEvidence.length > 300 || !Array.isArray(obj.codeSignals) || obj.codeSignals.length > 30) throw Error('Evidence row limit exceeded');
    for (const e of obj.uiEvidence) {
      if (!e || !idOk(e.id) || !['button','a','input','select','textarea','form','summary'].includes(e.tag) ||
          !intOk(e.line) || e.line < 1 || !intOk(e.column) || !safeText(e.label, 120) || !safeText(e.dataAction,120)) throw Error('Invalid UI evidence row');
    }
    for (const c of obj.codeSignals) {
      if (!c || !idOk(c.id) || !safeText(c.signal, 80) || !intOk(c.count) || !intOk(c.line) || c.line < 1 || c.evidenceLevel !== 'static-text-only') throw Error('Invalid code signal');
    }
    if (!obj.counts || obj.counts.interactiveElements !== obj.uiEvidence.length || obj.counts.codeSignals !== obj.codeSignals.length) throw Error('Evidence count mismatch');
    return obj;
  }
  try {
    const saved = scope.localStorage?.getItem(STORAGE);
    if (saved && saved.length < MAX_FILE) {
      const parsed = JSON.parse(saved);
      if (Array.isArray(parsed)) imported = parsed.slice(0, MAX_SITES).filter(item => {try{check(item);return true;}catch{return false;}});
    }
  } catch (_) { imported = []; }
  const all = () => [...SEED, ...imported.filter(a => !SEED.some(b => b.sourceSha256 === a.sourceSha256))];
  function summary() {
    const records = all();
    return {inspected:records.length, controls:records.reduce((n,r)=>n+r.uiEvidence.length,0),
      codeSignals:records.reduce((n,r)=>n+r.codeSignals.length,0), trusted:0, parityVerified:0, retireable:0};
  }
  function panel() {
    const records = all();const s=summary();
    return `<section class="panel" aria-label="Source-backed Site parity evidence"><div class="panel-header"><div><span class="kicker">EXACT SOURCE EVIDENCE</span><h2>Site capability atlas <small>v4.2</small></h2><p>Static source fingerprints and feature leads, not proof of working parity.</p></div></div><div class="panel-body">
      <div class="card-grid cols-4" style="margin-bottom:16px"><div class="kpi"><small>HTML sources scanned</small><strong>${s.inspected}</strong><small>Exact SHA-256 attached</small></div><div class="kpi"><small>Static UI controls</small><strong>${s.controls}</strong><small>Not tested interactions</small></div><div class="kpi"><small>Code signals</small><strong>${s.codeSignals}</strong><small>Pattern matches only</small></div><div class="kpi"><small>Verified parity</small><strong>${s.parityVerified}</strong><small>No retirement authority</small></div></div>
      <div class="table-wrap"><table><thead><tr><th>Inspected source</th><th>Observed controls</th><th>Signal types</th><th>Exact hash</th><th>Gate</th></tr></thead><tbody>${records.map(a=>`<tr><td><strong>${esc(a.title || a.fileName)}</strong><small>${esc(a.sourceId)}</small></td><td>${a.uiEvidence.length} static</td><td>${a.codeSignals.length} patterns</td><td><code title="${esc(a.sourceSha256)}">${esc(a.sourceSha256.slice(0,12))}…</code></td><td><span class="pill warning">Parity pending</span></td></tr>`).join('')}</tbody></table></div>
      <div class="spacer-16"></div><div class="card-action-group"><button class="secondary" data-action="import-site-parity">Import local HTML audit JSON</button><button class="subtle" data-action="export-site-parity">Export evidence + remaining gates</button></div>
      <p class="muted" style="margin-top:12px">Scanner extracts literal HTML controls and code-pattern signals. JS-rendered buttons may be absent. No code from imported files is executed. Original Sites stay active pending independent exact-source, data, mobile and rollback acceptance.</p>
      </div></section>`;
  }
  function save() { try { scope.localStorage?.setItem(STORAGE, JSON.stringify(imported)); } catch (error) {throw Error('Local storage unavailable: export a backup first');} }
  async function importFile() {
    const picker = scope.document.createElement('input');
    picker.type = 'file';picker.accept = '.json,application/json';
    picker.addEventListener('change', async () => {
      try {
        const file = picker.files?.[0];if (!file) return;
        if (file.size > MAX_FILE) throw Error('Site manifest exceeds 256 KiB');
        const obj = check(JSON.parse(await file.text()));
        if (all().some(a => a.sourceSha256 === obj.sourceSha256)) throw Error('Exact source hash already in the atlas');
        if (imported.length >= MAX_SITES) throw Error('Source registry is full');
        imported.push(obj);
        try {save();} catch(e) { imported.pop();throw e; }
        scope.dispatchEvent(new Event('hashchange'));
      } catch (error) { scope.alert('Site evidence rejected: '+error.message); }
    }, {once:true});picker.click();
  }
  function exportAudit() {
    const envelope={schema:'kernel-nexus-source-parity-export/v1',policy:'ZERO_SPEND',exportMode:'read-only',
      manifests:all(), gates:{sourceAuthenticated: false, functionalParityVerified:false,
        dataMigrationVerified:false, independentDeviceQA:false, rollbackTested:false,
        retirementApproved:false}, publicationChanged:false};
    const json=JSON.stringify(envelope,null,2);
    // On Android use the audited Storage Access Framework bridge, not an
    // unsupported blob: download inside the origin-locked WebView.
    if (scope.NexusNative?.exportJson) {
      scope.NexusNative.exportJson('kernel-nexus-site-parity-source-evidence.json',json);
      return;
    }
    const blob=new Blob([json],{type:'application/json'});
    const href=URL.createObjectURL(blob), anchor=scope.document.createElement('a');
    anchor.href=href;anchor.download='kernel-nexus-site-parity-source-evidence.json';anchor.click();
    setTimeout(()=>URL.revokeObjectURL(href),1000);
  }
  scope.KERNEL_SITE_PARITY = Object.freeze({panel,summary,check,all,importFile,exportAudit});
})(typeof window === 'undefined' ? globalThis : window);