/*
 * KERNEL+ Nexus Legacy Intake v1.
 * Deliberately a non-executing, lossy, privacy-aware conversion of operator
 * exports. No job progression, worker admission, Site retirement, entitlement
 * or independent verification survives this boundary. Preserve originals.
 */
'use strict';
(function (scope) {
  const SCHEMA = 'kernel-nexus-legacy-intake/v1';
  const MAX_ROWS = 500;
  function assert(test, message) { if (!test) throw new Error(message); }
  function bounded(value, max, label) {
    assert(typeof value === 'string' && value.trim().length > 0 && value.length <= max,
      'Invalid ' + label + ' (required text, max ' + max + ')');
    assert(!/[\u0000-\u001f\u007f]/.test(value), 'Control character rejected in ' + label);
    assert(!/password\s*=|bearer\s+|api[_-]?key\s*=|ssh-rsa|-----BEGIN PRIVATE KEY-----/i.test(value),
      'Possible credential rejected from ' + label);
    return value.trim();
  }
  function key(value) { return bounded(value, 160, 'source ID'); }
  function unique(items, id) {
    const seen = new Set();
    for (const item of items) {
      const k = key(item[id]);
      assert(!seen.has(k), 'Duplicate legacy ID: ' + k);
      seen.add(k);
    }
  }
  function version(raw) {
    assert(raw && typeof raw === 'object' && !Array.isArray(raw), 'Legacy input must be a JSON object');
    if (raw.schema === 1 && Array.isArray(raw.jobs) && Array.isArray(raw.events)) return 'kernel-execution-ledger-v1';
    if (raw.schema_version === 'kernel.site-foundry.inventory/v1' && Array.isArray(raw.records)) return 'kernel.site-foundry.inventory/v1';
    throw new Error('Unsupported legacy schema; no data changed');
  }
  function fromControl(raw) {
    assert(raw.jobs.length <= MAX_ROWS, 'Legacy job count exceeds bounded import');
    assert(raw.events.length <= 50000, 'Legacy event count exceeds bound');
    unique(raw.jobs, 'id');
    const rows = raw.jobs.map(job => {
      assert(job && typeof job === 'object' && !Array.isArray(job), 'Invalid legacy job');
      assert(Number.isInteger(job.stage) && job.stage >= 0 && job.stage <= 4, 'Unknown legacy stage');
      assert(job.receipts === undefined || (Array.isArray(job.receipts) && job.receipts.length <= 1000), 'Invalid receipt list');
      const id = key(job.id);
      const title = bounded(job.title, 180, 'legacy job title');
      return {
        id, title, project: typeof job.project === 'string' ? bounded(job.project, 100, 'project') : 'unspecified',
        reportedStage: job.stage, reportedStageTrusted: false,
        reportedReceiptCount: job.receipts?.length || 0,
        reportedLeasePresent: Boolean(job.lease),
        needsExactSourceAndPermissionReview: true,
        enablementAuthorised: false, independentVerification: false
      };
    });
    return {schema: SCHEMA, origin: 'kernel-execution-ledger-v1', category: 'historic-execution-ledger',
      description: 'Read-only historical job summary; source stage is a claim and never maps to Nexus verified/enabled.',
      sourceCount: rows.length, discardedSensitiveFields: true, reportedEventCount: raw.events.length,
      originalJobsRetainedInSource: true, records: rows, authority: 'NONE', zeroSpend: true, retirementApproved: false};
  }
  function fromFoundry(raw) {
    assert(raw.records.length <= MAX_ROWS, 'Site inventory count exceeds bounded import');
    unique(raw.records, 'id');
    const providers = new Set(['ChatGPT Sites','Base44','Connector']);
    const evidences = new Set(['USER_REPORTED','SCREENSHOT_OBSERVED','CONNECTOR_LISTED']);
    const rows = raw.records.map(item => {
      assert(item && typeof item === 'object' && !Array.isArray(item), 'Invalid legacy surface');
      assert(providers.has(item.platform), 'Unknown provider');
      assert(evidences.has(item.evidence), 'Unknown evidence level');
      return {
        id: key(item.id), title: bounded(item.name, 160, 'surface name'),
        provider: item.platform, sourceEvidenceLevel: item.evidence,
        sourceStageClaim: typeof item.stage === 'string' ? bounded(item.stage, 100, 'source stage') : 'UNKNOWN',
        sourceReviewed: false, sourceUrlVerified: false,
        liveHealthVerified: false, permissionsVerified: false,
        retirementApproved: false, productionWriteAuthorised: false
      };
    });
    return {schema: SCHEMA, origin: 'kernel.site-foundry.inventory/v1', category: 'historic-site-inventory',
      description: 'Operator-entered inventory only; provider status, source ownership and actual Sites health unverified.',
      sourceCount: rows.length, discardedSensitiveFields: true, originalJobsRetainedInSource: true,
      records: rows, authority: 'NONE', zeroSpend: true, retirementApproved: false};
  }
  // Deterministic SHA-256 for historical import deduplication, including
  // standalone/file:// previews where crypto.subtle is absent. This is a
  // fingerprint, NEVER a provenance signature or verification receipt.
  function sha256Hex(input) {
    const data = new TextEncoder().encode(input);
    if (data.length > 2 * 1024 * 1024) throw new Error('Fingerprint exceeds 2 MB bound');
    const padded = new Uint8Array(Math.ceil((data.length + 9) / 64) * 64);
    padded.set(data); padded[data.length] = 0x80;
    const view = new DataView(padded.buffer);
    const bits = data.length * 8;
    view.setUint32(padded.length - 8, Math.floor(bits / 0x100000000));
    view.setUint32(padded.length - 4, bits >>> 0);
    const k = [
      0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
      0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
      0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
      0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
      0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
      0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
      0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
      0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
    ];
    const h = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
    const rotr = (v,b) => (v >>> b) | (v << (32 - b));
    const w = new Uint32Array(64);
    for (let off=0; off<padded.length; off+=64) {
      for(let i=0;i<16;i++) w[i]=view.getUint32(off+4*i);
      for(let i=16;i<64;i++) {
        const x=w[i-15], y=w[i-2];
        const s0=rotr(x,7)^rotr(x,18)^(x>>>3);
        const s1=rotr(y,17)^rotr(y,19)^(y>>>10);
        w[i]=(w[i-16]+s0+w[i-7]+s1)>>>0;
      }
      let [a,b,c,d,e,f,g,i] = Array.from(h);
      for(let t=0;t<64;t++) {
        const s1=rotr(e,6)^rotr(e,11)^rotr(e,25);
        const ch=(e&f)^((~e)&g);
        const temp1=(i+s1+ch+k[t]+w[t])>>>0;
        const s0=rotr(a,2)^rotr(a,13)^rotr(a,22);
        const maj=(a&b)^(a&c)^(b&c);
        const temp2=(s0+maj)>>>0;
        i=g; g=f; f=e; e=(d+temp1)>>>0; d=c; c=b; b=a; a=(temp1+temp2)>>>0;
      }
      const next=[a,b,c,d,e,f,g,i];
      for(let j=0;j<8;j++) h[j]=(h[j]+next[j])>>>0;
    }
    return Array.from(h,n=>n.toString(16).padStart(8,'0')).join('');
  }
  function convert(raw) {
    const type = version(raw);
    const packet = type === 'kernel-execution-ledger-v1' ? fromControl(raw) : fromFoundry(raw);
    // Synthetic or claimed source stages must never be mistaken for trusted Nexus gate progression.
    assert(packet.records.every(r => r.enablementAuthorised !== true && r.productionWriteAuthorised !== true),
      'Legacy import attempted to grant external authority');
    return packet;
  }
  const API = Object.freeze({schema: SCHEMA, convert, version, sha256Hex});
  scope.NEXUS_LEGACY_MIGRATE = API;
  if (typeof module === 'object' && module.exports) module.exports = API;
})(typeof window === 'object' ? window : globalThis);
