'use strict';
const assert = require('node:assert/strict');
const migration = require('../assets/migration.js');
const {createHash} = require('node:crypto');
function job(n,stage=0) {return {id:'KEX-'+String(n).padStart(3,'0'),title:'Legacy job '+n,project:'work',stage,receipts:[{token:'discard-me'}],lease:{token:'discard-me'}};}
function surface(id) {return {id,name:'Surface '+id,platform:'ChatGPT Sites',evidence:'SCREENSHOT_OBSERVED',stage:'READY',ref:'SECRET_DO_NOT_EXPORT',owner:'owner'};}
const control={schema:1,exportedAt:'2026-11-18',jobs:[job(1,4),job(2,2)],events:[{token:'discard-me'}]};
const foundry={schema_version:'kernel.site-foundry.inventory/v1',records:[surface('s1'),surface('s2')]};
let p=migration.convert(control);
assert.equal(p.records.length,2);
assert.equal(p.authority,'NONE');
assert.equal(p.records[0].reportedStage,4);
assert.equal(p.records[0].independentVerification,false);
assert.equal(p.records[0].enablementAuthorised,false);
assert.ok(!JSON.stringify(p).includes('discard-me'));
assert.equal(p.reportedEventCount,1);
let s=migration.convert(foundry);
assert.equal(s.records[0].sourceReviewed,false);
assert.equal(s.records[0].retirementApproved,false);
assert.ok(!JSON.stringify(s).includes('SECRET_DO_NOT_EXPORT'));
assert.throws(()=>migration.convert({schema:'bogus'}),/Unsupported/);
assert.throws(()=>migration.convert({...control,jobs:[job(1),job(1)]}),/Duplicate/);
assert.throws(()=>migration.convert({...control,jobs:[job(1,-1)]}),/stage/);
assert.throws(()=>migration.convert({...control,jobs:[job(1,5)]}),/stage/);
assert.throws(()=>migration.convert({...control,jobs:[{...job(1),title:'Bearer xyz'}]}),/credential/);
assert.throws(()=>migration.convert({...foundry,records:[{...surface('a'),evidence:'VERIFIED'}]}),/evidence/);
assert.throws(()=>migration.convert({...foundry,records:[{...surface('a'),platform:'Unknown SaaS'}]}),/provider/);
assert.throws(()=>migration.convert({...foundry,records:[surface('a'),surface('a')]}),/Duplicate/);
assert.throws(()=>migration.convert({...foundry,records:new Array(501).fill(surface('a'))}),/bounded/);
assert.equal(migration.version(control),'kernel-execution-ledger-v1');
for (const input of ['', 'abc', 'Hello world', '🙂📦 Nexus', 'x'.repeat(1000), JSON.stringify(control), 'y'.repeat(1024*1024)]) {
  assert.equal(migration.sha256Hex(input),createHash('sha256').update(input).digest('hex'));
}
assert.throws(()=>migration.sha256Hex('Z'.repeat(2*1024*1024+1)),/2 MB/);
console.log('NEXUS LEGACY MIGRATION: 23 assertions PASS');
