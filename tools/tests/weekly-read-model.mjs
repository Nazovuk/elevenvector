// Local qualification only. Refuse any nonlocal connection; all seeded changes roll back.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import { createRequire } from 'node:module';
import { WEEKLY_BULLETIN_SQL } from '../../apps/web/src/lib/weekly.ts';
const require=createRequire(import.meta.url);
const { Client }=require('pg');
const ts=require('typescript');
const url=process.env.EV_WEEKLY_TEST_DATABASE_URL;
assert.ok(url,'Set EV_WEEKLY_TEST_DATABASE_URL to a migrated disposable PostgreSQL 17 database');
assert.ok(['127.0.0.1','localhost','::1'].includes(new URL(url).hostname),'LOCAL ONLY');
const dbSource=fs.readFileSync(new URL('../../apps/web/src/lib/db.ts',import.meta.url),'utf8');
const readiness=dbSource.match(/const READINESS_JOINS = (`[\s\S]*?`);/)[1];
const unavailable=dbSource.match(/function unavailableReasonSql[\s\S]*?\n}\n/)[0];
const select=dbSource.match(/function fixtureSelect[\s\S]*?\n}\n/)[0];
const compiled=ts.transpileModule(`const READINESS_JOINS=${readiness};${unavailable}${select}`,{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
const fixturesSql=new Function(compiled+"; return fixtureSelect('SHADOW', true);")()+` WHERE fixture.kickoff_at>=($1::date::timestamp AT TIME ZONE 'Europe/London') AND fixture.kickoff_at<(($1::date+7)::timestamp AT TIME ZONE 'Europe/London') ORDER BY fixture.kickoff_at,fixture.id LIMIT 1001`;
async function local(fn) { const c=new Client({connectionString:url}); await c.connect();await c.query('BEGIN');try {await fn(c);}finally{await c.query('ROLLBACK');await c.end();} }
function at(stamp){return WEEKLY_BULLETIN_SQL.replaceAll('CURRENT_TIMESTAMP',`TIMESTAMPTZ '${stamp}'`);}
async function bulletin(c,stamp='2026-11-03T12:00:00Z'){return (await c.query(at(stamp))).rows[0];}
async function seed(c,monday='2026-11-02',cursor='2026-11-07',status='PARTIAL'){
 await c.query(`INSERT INTO weekly_fixture_bulletins(week_start,week_end,registry_version,provider_date,partitions_completed,chunk,chunk_a_complete,chunk_b_complete,status) VALUES($1::date,$1::date+7,'weekly-test',$2,5,'B',true,$3='COMPLETE',$3)`,[monday,cursor,status]);
}
test('both weekly SQL projections execute against complete migrated schema',()=>local(async c=>{
 await c.query('SET TRANSACTION READ ONLY');
 const b=await bulletin(c);assert.equal(b.days.length,7);assert.equal(b.status,'PARTIAL');assert.ok(b.days.every(d=>!d.acquired));
 assert.equal((await c.query(fixturesSql,['2026-11-02'])).rows.length,0);
 assert.doesNotMatch(fixturesSql,/SELECT\s+\*/i);assert.match(fixturesSql,/LIMIT 1001/);
 await assert.rejects(c.query("INSERT INTO teams(canonical_name,team_class) VALUES('forbidden','UNKNOWN')"),e=>e.code==='25006');
}));
test('five completed partitions cannot claim Saturday/Sunday are empty',()=>local(async c=>{
 await seed(c);const b=await bulletin(c);assert.equal(b.status,'PARTIAL');assert.equal(b.days.filter(d=>d.acquired).length,5);assert.deepEqual(b.pending_partitions,['2026-11-07','2026-11-08']);
}));
test('COMPLETE has seven acquired London dates and no pending partitions',()=>local(async c=>{
 await seed(c,'2026-11-02','2026-11-09','COMPLETE');const b=await bulletin(c);assert.equal(b.status,'COMPLETE');assert.ok(b.days.every(d=>d.acquired));assert.deepEqual(b.pending_partitions,[]);
}));
test('BST week requires eight physical UTC dates, never seven independent jobs',()=>local(async c=>{
 const b=await bulletin(c,'2026-07-06T00:30:00Z');assert.equal(b.week_start,'2026-07-06');assert.equal(b.days.length,7);assert.equal(b.pending_partitions.length,8);assert.equal(b.pending_partitions[0],'2026-07-05');
 await seed(c,'2026-07-06','2026-07-07');const a=await bulletin(c,'2026-07-06T00:30:00Z');assert.equal(a.days[0].acquired,true);assert.equal(a.days[1].acquired,false);
}));
test('London midnight and DST rollover retain canonical Monday boundary',()=>local(async c=>{
 for(const [stamp,monday] of [['2026-07-05T23:30:00Z','2026-07-06'],['2026-11-01T23:30:00Z','2026-10-26'],['2026-03-29T01:30:00Z','2026-03-23'],['2026-10-25T01:30:00Z','2026-10-19']]) assert.equal((await bulletin(c,stamp)).week_start,monday);
}));
test('ACQUIRING requires current running near phase, not stale RUNNING/far',()=>local(async c=>{
 await seed(c);
 await c.query(`INSERT INTO football_scheduler_runs(id,started_at,code_commit,policy_version,state,phase,trigger_source) VALUES(gen_random_uuid(),'2026-11-03T11:59:50Z','test','test','RUNNING','near','MANUAL_CANONICAL')`);
 assert.equal((await bulletin(c)).status,'ACQUIRING');assert.equal((await bulletin(c,'2026-11-03T12:01:00Z')).status,'PARTIAL');
}));
test('BLOCKED uses current-week persisted reason, unrelated week is ignored',()=>local(async c=>{
 await seed(c);
 await c.query(`INSERT INTO football_scheduler_runs(id,started_at,code_commit,policy_version,state,phase,trigger_source,detail) VALUES(gen_random_uuid(),'2026-11-03T11:58:00Z','test','test','PARTIAL','near','MANUAL_CANONICAL',$1)`,[{phases:{near:{week_start:'2026-11-02',status:'BLOCKED_WEEKLY_CANONICALIZATION_REVIEW'}}}]);
 assert.equal((await bulletin(c)).status,'BLOCKED');assert.equal((await bulletin(c)).acquisition_reason,'BLOCKED_WEEKLY_CANONICALIZATION_REVIEW');
}));
