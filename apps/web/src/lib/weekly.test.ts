import assert from "node:assert/strict";
import test from "node:test";
import { londonDay, marketEvidenceState, projectWeeklyFixture, qualityThreshold, type WeeklyEvidenceRow } from "./weekly.ts";
import type { DailyFixture } from "./types.ts";
import { reasonLabel } from "./format.ts";
const fixture = { kickoffAt: "2026-11-04T19:00:00Z", marketAvailable: false, marketFreshness: null, predictionStage: null, forecastUnavailableReason: "ARTIFACT_TEAM_SCOPE_INCOMPATIBLE", feq: null, baq: null, decisionSnapshotId: null } as DailyFixture;
const row: WeeklyEvidenceRow = { feature_present:false,market_eligible:true,artifact_id:null,artifact_hash:null,forecast_at:null,decided_at:null,decision_policy_version:null,source_provider:null,provider_event_id:null,retrieved_at:null,completion_state:null,market_outcome:null,market_reason:null,attempt_at:null,retry_after:null,legacy_attempt_at:null,aligned_intelligence:false };
test("London dates preserve summer/winter midnight and DST boundaries",()=>{
 assert.equal(londonDay("2026-07-05T23:30:00Z"),"2026-07-06");
 assert.equal(londonDay("2026-11-01T23:30:00Z"),"2026-11-01");
 assert.equal(londonDay("2026-03-29T00:30:00Z"),"2026-03-29");
 assert.equal(londonDay("2026-10-25T01:30:00Z"),"2026-10-25");
});
for (const [outcome, expected] of [[null,"NOT_ATTEMPTED"],["SUCCESS","NOT_YET_ASSESSED"],["NO_QUOTE","NO_QUOTE"],["MATCHING_FAILED","MATCHING_FAILED"],["RETRYABLE_FAILURE","RETRYABLE_FAILURE"],["TERMINAL_PROVIDER_FAILURE","TERMINAL_FAILURE"]]) {
 test(`market outcome ${outcome} remains ${expected}`,()=>assert.equal(marketEvidenceState(fixture,{...row,market_outcome:outcome}),expected));
}
test("legacy attempted is not invented NO_QUOTE",()=>assert.equal(marketEvidenceState(fixture,{...row,legacy_attempt_at:"2026-11-03Z"}),"NOT_YET_ASSESSED"));
test("persisted stale or incomplete quote is never current",()=>{
 for (const freshness of ["STALE","UNKNOWN",null]) assert.equal(marketEvidenceState({...fixture,marketAvailable:true,marketFreshness:freshness},{...row,completion_state:"COMPLETE"}),"STALE");
 assert.equal(marketEvidenceState({...fixture,marketAvailable:true,marketFreshness:"FRESH"},{...row,completion_state:"INCOMPLETE"}),"STALE");
 assert.equal(marketEvidenceState({...fixture,marketAvailable:true,marketFreshness:"FRESH"},{...row,completion_state:"COMPLETE"}),"AVAILABLE");
});
test("quality and evidence are independent, null is not zero",()=>{
 const item=projectWeeklyFixture({...fixture,predictionStage:"EARLY"},{...row,feature_present:true},"2026-11-03T12:00:00Z");
 assert.equal(item.fixture.feq,null);assert.equal(item.fixture.baq,null);assert.equal(item.complete,false);assert.equal(item.featurePresent,true);assert.equal(item.forecastReason,null);
 assert.match(qualityThreshold(null),/not available/);assert.match(qualityThreshold("unknown"),/not available/);
 assert.match(qualityThreshold("decision-v1.0.0-provisional-research"),/^70/);
});
test("outside window does not promise future inference; scope is distinct from history",()=>{
 assert.equal(projectWeeklyFixture(fixture,row,"2026-11-01T12:00:00Z").forecastReason,"EARLY_WINDOW_NOT_OPEN");
 assert.equal(projectWeeklyFixture(fixture,row,"2026-11-03T12:00:00Z").forecastReason,"ARTIFACT_TEAM_SCOPE_INCOMPATIBLE");
 assert.equal(reasonLabel("ARTIFACT_TEAM_SCOPE_INCOMPATIBLE"),"Team outside certified model scope");
 assert.doesNotMatch(reasonLabel("PREDICTION_INCOMPATIBLE"),/history/i);
 assert.match(reasonLabel("TEAM_HISTORY_INSUFFICIENT"),/History insufficient/);
});
test("complete evidence requires aligned comparison and assessed decision",()=>{
 const f={...fixture,predictionStage:"EARLY",marketAvailable:true,marketFreshness:"FRESH",decisionSnapshotId:"decision"};
 const r={...row,feature_present:true,completion_state:"COMPLETE",aligned_intelligence:true};
 assert.equal(projectWeeklyFixture(f,r,"2026-11-03T12:00:00Z").complete,true);
 assert.equal(projectWeeklyFixture(f,{...r,aligned_intelligence:false},"2026-11-03T12:00:00Z").complete,false);
});
