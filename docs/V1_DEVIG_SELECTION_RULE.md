# ElevenVector V1 De-vig Benchmark & Selection Rule

**Status:** Pre-freeze canonical design

## Objective

Define how William Hill raw odds are converted into fair market probabilities for edge analysis without choosing a margin-removal method by intuition.

## 1. Mandatory methods

Benchmark at least:
- proportional normalisation;
- additive method where valid;
- power method;
- Shin-style method for 1X2 where implementation is numerically stable.

## 2. Historical evaluation

For each method evaluate rolling timestamp-safe quote snapshots against realised outcomes and, where possible, near-closing market calibration.

Slice by:
- market type;
- odds/probability band;
- competition family;
- quote stage;
- favourite/draw/longshot outcome class.

## 3. Primary criteria

A method qualifies only if:
- produces valid probability simplex;
- stable across normal overround ranges;
- no severe calibration pathology;
- no unstable edge creation from small price changes.

Select using combined out-of-sample calibration/proper-score evidence, not ROI.

## 4. Default fallback

Until sufficient historical William Hill evidence exists, proportional normalisation is the transparent V1 fallback baseline.

The UI/research record must expose `devig_method`.

## 5. Sensitivity rule

For candidate recommendations, optionally compute edge under the qualified de-vig set.

If actionability exists only under one method and disappears under other plausible qualified methods, tag `DEVIG_SENSITIVE` and reduce actionability/confidence according to policy.

## 6. Binary markets

BTTS and O/U may require a different selected method from 1X2. Do not force one universal method.

## 7. No target leakage

Method selection uses development/rolling historical data only. Final evaluation periods remain untouched.

## 8. Versioning

Store method name, parameters, implementation version and selection report version with each fair market probability.
