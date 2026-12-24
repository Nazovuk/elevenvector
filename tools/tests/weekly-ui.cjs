// Isolated SSR component tests; no application runtime switches or external IO.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const Module=require('node:module');
const ts=require('typescript');
const root=path.resolve(__dirname,'../../apps/web/src');
const resolve=Module._resolveFilename;
Module._resolveFilename=function(name,parent,...rest){return resolve.call(this,name.startsWith('@/')?path.join(root,name.slice(2)):name,parent,...rest)};
for(const ext of ['.ts','.tsx']) require.extensions[ext]=(mod,file)=>mod._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText,file);
const {createElement}=require('react');
const {renderToStaticMarkup}=require('react-dom/server');
const {WeeklyIntelligenceBoard}=require(path.join(root,'components/weekly-board.tsx'));
const {projectWeeklyFixture}=require(path.join(root,'lib/weekly.ts'));
const f={id:'00000000-0000-4000-8000-000000000001',kickoffAt:'2026-11-03T19:45:00Z',fixtureStatus:'SCHEDULED',homeTeam:'Home test team',awayTeam:'Away test team',competition:'Test competition',probabilities:null,predictionStage:null,marketAvailable:false,marketOdds:null,marketFreshness:null,decisionSnapshotId:null,reasonCodes:[],feq:null,baq:null,forecastUnavailableReason:'ARTIFACT_TEAM_SCOPE_INCOMPATIBLE'};
const r={feature_present:true,market_eligible:true,artifact_id:null,artifact_hash:null,forecast_at:null,decided_at:null,decision_policy_version:null,source_provider:null,provider_event_id:null,retrieved_at:null,completion_state:null,market_outcome:null,market_reason:null,attempt_at:null,retry_after:null,legacy_attempt_at:null,aligned_intelligence:false};
const b={now:'2026-11-03T12:00:00Z',weekStart:'2026-11-02',weekEnd:'2026-11-08',status:'PARTIAL',storedStatus:'PARTIAL',lastAcquiredAt:null,days:Array.from({length:7},(_,i)=>({date:`2026-11-0${i+2}`,acquired:i<5})),pendingPartitions:['2026-11-07','2026-11-08'],acquisitionReason:null,fixtures:[projectWeeklyFixture(f,r,'2026-11-03T12:00:00Z')]};
const render=(data=b,state='CONNECTED')=>renderToStaticMarkup(createElement(WeeklyIntelligenceBoard,{result:{data,databaseState:state,message:null},champion:{data:{availability:"NO_CHAMPION",reason:"Test registry"},databaseState:"CONNECTED",message:null}}));
test('seven groups, partial coverage, unknown weekend and direct Shadow navigation',()=>{let h=render();assert.equal((h.match(/class="weekly-day"/g)||[]).length,7);assert.match(h,/PARTIAL/);assert.match(h,/provisional count/);assert.match(h,/count for this date is unknown/);assert.match(h,/\/matches\/00000000-0000-4000-8000-000000000001\?mode=SHADOW/);assert.doesNotMatch(h,/Insufficient compatible history/);assert.match(h,/Team outside certified model scope/);});
test('missing market and scores stay unassessed, no invented zero odds',()=>{const h=render();assert.match(h,/NOT ATTEMPTED/);assert.match(h,/FEQ unavailable/);assert.match(h,/BAQ unavailable/);assert.match(h,/Decision not yet assessed/);assert.doesNotMatch(h,/H 0/);assert.match(h,/No Production champion/);});
test('persisted probabilities, artifact and assessed abstention remain observational',()=>{const item=projectWeeklyFixture({...f,predictionStage:'EARLY',probabilities:{ONE_X_TWO:{home:.417,draw:.223,away:.36}},decisionSnapshotId:'decision',decisionState:'PASS_DATA',reasonCodes:['FEATURE_QUALITY_LOW'],feq:60.5,baq:0,probabilitySource:'RAW'},{...r,artifact_hash:'6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10',decision_policy_version:'decision-v1.0.0-provisional-research'},b.now);const h=render({...b,fixtures:[item]});assert.match(h,/41.7%/);assert.match(h,/B3/);assert.match(h,/FEATURE_QUALITY_LOW/);assert.match(h,/70 · provisional policy floor/);assert.match(h,/PASS_DATA|Pass data/);assert.match(h,/BAQ.*0/);assert.match(h,/unvalidated/);});
test('empty complete bulletin and read error remain different',()=>{assert.match(render({...b,status:'COMPLETE',fixtures:[],days:b.days.map(d=>({...d,acquired:true})),pendingPartitions:[]}),/No governed fixtures persisted for this acquired date/);for(const state of ['NOT_CONFIGURED','UNAVAILABLE'])assert.match(render(null,state),/Weekly evidence is unavailable/);});
test('all market states render their own exact label',()=>{for(const [outcome,label]of [['NO_QUOTE','NO QUOTE'],['MATCHING_FAILED','MATCHING FAILED'],['RETRYABLE_FAILURE','RETRYABLE FAILURE'],['TERMINAL_PROVIDER_FAILURE','TERMINAL FAILURE'],['SUCCESS','NOT YET ASSESSED']])assert.ok(render({...b,fixtures:[projectWeeklyFixture(f,{...r,market_outcome:outcome},b.now)]}).includes(label));});
test('ACQUIRING and BLOCKED describe operations without rewriting persisted PARTIAL',()=>{for(const status of ['ACQUIRING','BLOCKED']){const h=render({...b,status,acquisitionReason:status==='BLOCKED'?'BLOCKED_WEEKLY_CANONICALIZATION_REVIEW':null});assert.ok(h.includes(status));assert.match(h,/Stored bulletin: PARTIAL/);assert.match(h,/provisional count/);assert.doesNotMatch(h,/estimated completion|\bETA\b/i);}});
test('current and stale persisted prices retain source and timestamps',()=>{for(const freshness of ['FRESH','STALE']){const item=projectWeeklyFixture({...f,marketAvailable:true,marketFreshness:freshness,marketOdds:{HOME:2.1,DRAW:3.3,AWAY:3.8},marketObservedAt:'2026-11-03T11:00:00Z'},{...r,completion_state:'COMPLETE',source_provider:'ODDS_API_IO',provider_event_id:'test-event',retrieved_at:'2026-11-03T11:00:00Z'},b.now);const h=render({...b,fixtures:[item]});assert.match(h,/2.10/);assert.match(h,/ODDS_API_IO/);assert.match(h,/test-event/);assert.match(h,/Observed:/);assert.match(h,/Retrieved:/);assert.match(h,freshness==='FRESH'?/AVAILABLE/:/STALE/);}});

test('feature attempt reasons and retry timestamps remain distinct from missing evidence',()=>{
 for(const [extra,expected,reason] of [
  [{feature_present:false},'WAITING','Awaiting scheduled feature processing'],
  [{feature_present:false,feature_attempt_state:'EVIDENCE_COMPONENT_RESULT_BOUND',feature_attempt_at:'2026-11-03T10:00:00Z',feature_retry_after:'2026-11-03T16:00:00Z'},'FAILED','EVIDENCE_COMPONENT_RESULT_BOUND'],
  [{feature_present:true},'COMPLETED','Snapshot persisted'],
 ]) {const item=projectWeeklyFixture(f,{...r,...extra},b.now);assert.equal(item.featureState,expected);assert.equal(item.featureReason,reason);const html=render({...b,fixtures:[item]});assert.ok(html.includes(reason));if(extra.feature_retry_after)assert.match(html,/Feature retry not before/);}
 const eligible={...f,forecastUnavailableReason:'FEATURE_SNAPSHOT_UNAVAILABLE'};
 assert.equal(projectWeeklyFixture(eligible,{...r,feature_present:false},b.now).featureState,'WAITING');
 assert.equal(projectWeeklyFixture({...eligible,kickoffAt:'2026-11-03T10:00:00Z'},{...r,feature_present:false},b.now).featureState,'UNAVAILABLE');
 assert.equal(projectWeeklyFixture(eligible,{...r,feature_present:false,feature_attempt_state:'OTHER_RETAINED_REASON'},b.now).featureState,'ATTEMPTED');
});
