# Highlightly Final Representative Wave

**Date:** 2026-08-11  
**Status:** Gate 1 empirical supplement

This document supplements `HIGHLIGHTLY_CROSS_LEAGUE_AUDIT.md` with the final representative sampling wave used to close broad structured-provider validation.

## England — Championship

Provider identity resolved to league ID `34824`, season `2026`.

After relevant pagination, no completed 2026 fixture was available in the sampled response set as of the audit date. This is not evidence of unsupported coverage. Classification remains `NO_COMPLETED_SAMPLE` / current-season sample pending until the competition produces a completed fixture in provider data.

## Germany — 2. Bundesliga

Sample fixture: Energie Cottbus vs Hannover 96, 2026-08-09, fixture `1341291669`.

Observed:
- 22 starters total;
- 40 team statistics per side;
- 20-player box-score sample;
- Expected Goals present;
- Expected Assists present;
- Big Chances Created present;
- Possession present;
- Shots on/off target present;
- Key Passes present;
- Passes Into Final Third present;
- Successful Tackles present;
- Interceptions present;
- yellow/red cards present.

Interpretation: **Rich / A-class first sample**. The sampled match exposes the full critical feature set needed for high-depth modelling.

## France — Ligue 2

Sample fixture: Pau FC vs Annecy, 2026-08-08, fixture `1321117863`.

Observed:
- 22 starters total;
- 38 team statistics per side;
- 20-player box-score sample;
- Big Chances Created present;
- Possession present;
- Shots on/off target present;
- Key Passes present;
- Passes Into Final Third present;
- Successful Tackles present;
- Interceptions present;
- yellow/red cards present;
- Expected Goals absent;
- Expected Assists absent.

Interpretation: **Broad / B-class first sample**. Strong structured and player-level coverage, but xG/xA cannot be assumed.

## Uruguay — Primera División

The first free-text identity attempt returned `IDENTITY_UNRESOLVED`. This is not evidence of unsupported coverage. The provider identity must be resolved from the league catalogue using broader country-level discovery and canonical provider ID/name matching.

## Bolivia — División Profesional

The first free-text identity attempt returned `IDENTITY_UNRESOLVED`. This is not evidence of unsupported coverage. The provider identity must be resolved from the league catalogue using broader country-level discovery and canonical provider ID/name matching.

## Provisional capability classes

- **A — Rich:** confirmed XI + rich team stats + player box + critical advanced features such as xG/xA/big chances and passing/defensive detail.
- **B — Broad:** confirmed XI + broad team stats + player box, but one or more advanced features such as xG/xA may be absent.
- **C — Basic:** confirmed XI + basic match stats, with material advanced-feature and/or player-box gaps.
- **D — Degraded:** fixture/history evidence exists but match-detail depth is insufficient; model must rely more heavily on recent results, market information, team/player history and contextual evidence while lowering confidence.

Current first-sample examples:
- A: Germany 2. Bundesliga; prior Argentina/Serbia/Brazil and other rich samples remain candidates subject to repeat-sample confirmation.
- B: France Ligue 2; Norway Eliteserien.
- C: Bulgaria First League; South Korea K League 1.

No permanent league grade should be assigned from one match. Runtime quality must remain fixture-aware because provider depth can vary within the same competition.
