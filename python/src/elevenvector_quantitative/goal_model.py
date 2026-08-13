"""Pure, local score-distribution inference for ElevenVector M5.

This module consumes resolved M4 feature observations only.  It does not fit
parameters, fetch providers, read credentials, access markets, or calibrate
probabilities.  Those responsibilities are deliberately deferred to later
milestones.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from .features import (
    DataClass,
    FeatureSnapshot,
    FeatureState,
    validate_feature_allowlist,
)

GOAL_MODEL_SPECIFICATION_VERSION = "goal-model-v1.0.0"
GOAL_MODEL_CONFIGURATION_VERSION = "goal-model-config-v1.0.0"


class GoalModelVariant(StrEnum):
    INDEPENDENT_POISSON = "INDEPENDENT_POISSON"
    DIXON_COLES = "DIXON_COLES"


class ModelDiagnosticCode(StrEnum):
    OK = "OK"
    INSUFFICIENT_FEATURES = "INSUFFICIENT_FEATURES"
    INVALID_INPUT = "INVALID_INPUT"
    NONFINITE_INTENSITY = "NONFINITE_INTENSITY"
    EXTREME_INTENSITY = "EXTREME_INTENSITY"
    INVALID_DC_RHO = "INVALID_DC_RHO"
    TAIL_TOLERANCE_FAILURE = "TAIL_TOLERANCE_FAILURE"
    NORMALIZATION_FAILURE = "NORMALIZATION_FAILURE"


@dataclass(frozen=True)
class ModelEligibility:
    """A structured inference gate; expected data gaps are not exceptions."""

    code: ModelDiagnosticCode
    reason: str

    @property
    def eligible(self) -> bool:
        return self.code is ModelDiagnosticCode.OK


@dataclass(frozen=True)
class GoalModelConfiguration:
    """Versioned numerical guardrails for the M5 mathematical specification."""

    version: str = GOAL_MODEL_CONFIGURATION_VERSION
    tail_tolerance: float = 1e-8
    probability_sum_tolerance: float = 1e-10
    initial_score_grid_max: int = 4
    maximum_score_grid_max: int = 64
    maximum_supported_intensity: float = 8.0
    block_extreme_intensity: bool = True


@dataclass(frozen=True)
class GoalModelInput:
    """Typed M5 latent-state input, deliberately independent of providers/markets."""

    competition_scoring_intercept: float
    home_advantage_log: float
    home_attack_log_strength: float
    home_defence_log_strength: float
    away_attack_log_strength: float
    away_defence_log_strength: float
    data_class: DataClass
    configuration_version: str = GOAL_MODEL_CONFIGURATION_VERSION
    model_specification_version: str = GOAL_MODEL_SPECIFICATION_VERSION
    dixon_coles_rho: float = 0.0
    # Reserved channels make future M6+ ownership explicit. M5 only accepts zero.
    home_log_intensity_adjustment: float = 0.0
    away_log_intensity_adjustment: float = 0.0


@dataclass(frozen=True)
class FeatureBridgeResult:
    """The sole M4-to-M5 bridge result."""

    input: GoalModelInput | None
    eligibility: ModelEligibility


@dataclass(frozen=True)
class OneXTwoProbabilities:
    home: float
    draw: float
    away: float


@dataclass(frozen=True)
class BinaryMarketProbabilities:
    yes: float
    no: float


@dataclass(frozen=True)
class GoalModelResult:
    """Immutable raw inference result derived solely from the joint score matrix."""

    variant: GoalModelVariant
    model_specification_version: str
    configuration_version: str
    data_class: DataClass
    lambda_home: float
    lambda_away: float
    dixon_coles_rho: float
    score_grid_max: int
    joint_score_probabilities: tuple[tuple[float, ...], ...]
    omitted_joint_tail_probability: float
    raw_grid_probability_mass: float
    raw_grid_mass_residual: float
    normalization_residual: float
    one_x_two: OneXTwoProbabilities
    btts: BinaryMarketProbabilities
    over_under_2_5: BinaryMarketProbabilities


@dataclass(frozen=True)
class ModelInference:
    result: GoalModelResult | None
    eligibility: ModelEligibility


def _is_finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _usable_feature(
    snapshot: FeatureSnapshot, scope: str, key: str
) -> tuple[float | None, str | None]:
    observation = snapshot.features.get(scope, {}).get(key)
    if observation is None:
        return None, f"{scope}.{key} is absent from the M4 snapshot"
    if observation.state not in (FeatureState.OBSERVED, FeatureState.DERIVED):
        return None, f"{scope}.{key} has unavailable state {observation.state.value}"
    if not _is_finite_number(observation.value):
        return None, f"{scope}.{key} has no finite numeric value"
    return float(observation.value), None


def input_from_feature_snapshot(
    snapshot: FeatureSnapshot,
    *,
    dixon_coles_rho: float = 0.0,
    configuration: GoalModelConfiguration = GoalModelConfiguration(),
) -> FeatureBridgeResult:
    """Build a model input from core M4 values without recomputing history.

    M4's away competition goal rate is the scoring intercept's natural-scale
    baseline; M4's home-advantage logarithm then reconstructs the canonical
    home environment.  Both competition rates are required evidence, even
    though only the away rate is transformed to ``mu_c`` here.
    """

    try:
        validate_feature_allowlist(snapshot.features)
    except ValueError as error:
        return FeatureBridgeResult(
            None,
            ModelEligibility(ModelDiagnosticCode.INVALID_INPUT, str(error)),
        )

    required = (
        ("competition", "competition.goal_rate_home"),
        ("competition", "competition.goal_rate_away"),
        ("competition", "competition.home_advantage_log"),
        ("home", "team.attack_state"),
        ("home", "team.defence_state"),
        ("away", "team.attack_state"),
        ("away", "team.defence_state"),
    )
    values: dict[tuple[str, str], float] = {}
    for scope, key in required:
        value, reason = _usable_feature(snapshot, scope, key)
        if reason is not None:
            return FeatureBridgeResult(
                None,
                ModelEligibility(ModelDiagnosticCode.INSUFFICIENT_FEATURES, reason),
            )
        values[(scope, key)] = value  # type: ignore[assignment]

    home_goal_rate = values[("competition", "competition.goal_rate_home")]
    away_goal_rate = values[("competition", "competition.goal_rate_away")]
    if home_goal_rate <= 0 or away_goal_rate <= 0:
        return FeatureBridgeResult(
            None,
            ModelEligibility(
                ModelDiagnosticCode.INVALID_INPUT,
                "competition goal-rate environment must be strictly positive",
            ),
        )

    home_advantage = values[("competition", "competition.home_advantage_log")]
    neutral = snapshot.features.get("fixture", {}).get("fixture.neutral_venue")
    if neutral is not None and neutral.state in (FeatureState.OBSERVED, FeatureState.DERIVED):
        if neutral.value is True:
            home_advantage = 0.0
        elif neutral.value is not False:
            return FeatureBridgeResult(
                None,
                ModelEligibility(
                    ModelDiagnosticCode.INVALID_INPUT,
                    "fixture.neutral_venue must be a boolean when available",
                ),
            )

    return FeatureBridgeResult(
        GoalModelInput(
            competition_scoring_intercept=math.log(away_goal_rate),
            home_advantage_log=home_advantage,
            home_attack_log_strength=values[("home", "team.attack_state")],
            home_defence_log_strength=values[("home", "team.defence_state")],
            away_attack_log_strength=values[("away", "team.attack_state")],
            away_defence_log_strength=values[("away", "team.defence_state")],
            data_class=snapshot.data_class,
            configuration_version=configuration.version,
            dixon_coles_rho=dixon_coles_rho,
        ),
        ModelEligibility(ModelDiagnosticCode.OK, "M4 core latent-state inputs are eligible"),
    )


def _validate_configuration(configuration: GoalModelConfiguration) -> None:
    if not configuration.version.strip():
        raise ValueError("goal-model configuration version must be non-empty")
    if not 0 < configuration.tail_tolerance < 1:
        raise ValueError("tail_tolerance must be between zero and one")
    if not 0 < configuration.probability_sum_tolerance < 1:
        raise ValueError("probability_sum_tolerance must be between zero and one")
    if configuration.initial_score_grid_max < 1:
        raise ValueError("initial_score_grid_max must include Dixon-Coles low-score cells")
    if configuration.maximum_score_grid_max < configuration.initial_score_grid_max:
        raise ValueError("maximum_score_grid_max must be at least initial_score_grid_max")
    if not _is_finite_number(configuration.maximum_supported_intensity) or (
        configuration.maximum_supported_intensity <= 0
    ):
        raise ValueError("maximum_supported_intensity must be finite and positive")


def _validate_input(
    model_input: GoalModelInput, configuration: GoalModelConfiguration
) -> ModelEligibility:
    if model_input.configuration_version != configuration.version:
        return ModelEligibility(
            ModelDiagnosticCode.INVALID_INPUT,
            "input configuration version does not match the active goal-model configuration",
        )
    if model_input.model_specification_version != GOAL_MODEL_SPECIFICATION_VERSION:
        return ModelEligibility(
            ModelDiagnosticCode.INVALID_INPUT,
            "input model specification version is not the active M5 specification",
        )
    values = (
        model_input.competition_scoring_intercept,
        model_input.home_advantage_log,
        model_input.home_attack_log_strength,
        model_input.home_defence_log_strength,
        model_input.away_attack_log_strength,
        model_input.away_defence_log_strength,
        model_input.dixon_coles_rho,
        model_input.home_log_intensity_adjustment,
        model_input.away_log_intensity_adjustment,
    )
    if not all(_is_finite_number(value) for value in values):
        return ModelEligibility(
            ModelDiagnosticCode.INVALID_INPUT, "all model inputs must be finite"
        )
    if (
        model_input.home_log_intensity_adjustment != 0
        or model_input.away_log_intensity_adjustment != 0
    ):
        return ModelEligibility(
            ModelDiagnosticCode.INVALID_INPUT,
            "future intensity-adjustment channels are not enabled in M5",
        )
    return ModelEligibility(ModelDiagnosticCode.OK, "input is valid")


def _intensities(model_input: GoalModelInput) -> tuple[float, float] | None:
    eta_home = (
        model_input.competition_scoring_intercept
        + model_input.home_advantage_log
        + model_input.home_attack_log_strength
        - model_input.away_defence_log_strength
    )
    eta_away = (
        model_input.competition_scoring_intercept
        + model_input.away_attack_log_strength
        - model_input.home_defence_log_strength
    )
    try:
        lambda_home = math.exp(eta_home)
        lambda_away = math.exp(eta_away)
    except OverflowError:
        return None
    if not _is_finite_number(lambda_home) or not _is_finite_number(lambda_away):
        return None
    if lambda_home <= 0 or lambda_away <= 0:
        return None
    return lambda_home, lambda_away


def _poisson_probabilities(intensity: float, maximum: int) -> tuple[float, ...]:
    probabilities = [math.exp(-intensity)]
    for score in range(1, maximum + 1):
        probabilities.append(probabilities[-1] * intensity / score)
    return tuple(probabilities)


def _adaptive_poisson_grid(
    lambda_home: float, lambda_away: float, configuration: GoalModelConfiguration
) -> tuple[int, tuple[float, ...], tuple[float, ...], float] | None:
    for maximum in range(
        configuration.initial_score_grid_max, configuration.maximum_score_grid_max + 1
    ):
        home = _poisson_probabilities(lambda_home, maximum)
        away = _poisson_probabilities(lambda_away, maximum)
        omitted_joint_mass = 1.0 - math.fsum(home) * math.fsum(away)
        if omitted_joint_mass <= configuration.tail_tolerance:
            return maximum, home, away, max(0.0, omitted_joint_mass)
    return None


def _dixon_coles_tau(
    home_score: int, away_score: int, lambda_home: float, lambda_away: float, rho: float
) -> float:
    if (home_score, away_score) == (0, 0):
        return 1 - lambda_home * lambda_away * rho
    if (home_score, away_score) == (0, 1):
        return 1 + lambda_home * rho
    if (home_score, away_score) == (1, 0):
        return 1 + lambda_away * rho
    if (home_score, away_score) == (1, 1):
        return 1 - rho
    return 1.0


def _score_matrix(
    home: Sequence[float],
    away: Sequence[float],
    lambda_home: float,
    lambda_away: float,
    variant: GoalModelVariant,
    rho: float,
) -> tuple[tuple[tuple[float, ...], ...], ModelEligibility]:
    matrix: list[tuple[float, ...]] = []
    for home_score, home_probability in enumerate(home):
        row: list[float] = []
        for away_score, away_probability in enumerate(away):
            tau = (
                _dixon_coles_tau(home_score, away_score, lambda_home, lambda_away, rho)
                if variant is GoalModelVariant.DIXON_COLES
                else 1.0
            )
            if not _is_finite_number(tau) or tau < 0:
                return (), ModelEligibility(
                    ModelDiagnosticCode.INVALID_DC_RHO,
                    "Dixon-Coles rho creates a negative or non-finite tau "
                    f"at {home_score}-{away_score}",
                )
            probability = tau * home_probability * away_probability
            if not _is_finite_number(probability) or probability < 0:
                return (), ModelEligibility(
                    ModelDiagnosticCode.NORMALIZATION_FAILURE,
                    "score matrix contains a non-finite or negative raw probability",
                )
            row.append(probability)
        matrix.append(tuple(row))
    return tuple(matrix), ModelEligibility(ModelDiagnosticCode.OK, "raw score matrix is valid")


def reconstruct_scoreline_probability(
    *,
    home_goals: int,
    away_goals: int,
    lambda_home: float,
    lambda_away: float,
    variant: GoalModelVariant,
    dixon_coles_rho: float = 0.0,
    configuration: GoalModelConfiguration = GoalModelConfiguration(),
) -> float | None:
    """Rebuild one exact-score probability using the frozen M5 matrix semantics."""

    if home_goals < 0 or away_goals < 0:
        raise ValueError("scoreline goals cannot be negative")
    _validate_configuration(configuration)
    if not all(_is_finite_number(value) and value > 0 for value in (lambda_home, lambda_away)):
        return None
    if not _is_finite_number(dixon_coles_rho) or not -1 < dixon_coles_rho < 1:
        return None
    grid = _adaptive_poisson_grid(lambda_home, lambda_away, configuration)
    if grid is None:
        return None
    maximum, home, away, _omitted_mass = grid
    if home_goals > maximum or away_goals > maximum:
        return None
    matrix, eligibility = _score_matrix(
        home,
        away,
        lambda_home,
        lambda_away,
        variant,
        dixon_coles_rho if variant is GoalModelVariant.DIXON_COLES else 0.0,
    )
    if not eligibility.eligible:
        return None
    raw_mass = math.fsum(probability for matrix_row in matrix for probability in matrix_row)
    if not _is_finite_number(raw_mass) or raw_mass <= 0:
        return None
    return matrix[home_goals][away_goals] / raw_mass


def _derive_markets(
    matrix: tuple[tuple[float, ...], ...],
) -> tuple[OneXTwoProbabilities, BinaryMarketProbabilities, BinaryMarketProbabilities]:
    home = math.fsum(
        probability
        for home_score, row in enumerate(matrix)
        for away_score, probability in enumerate(row)
        if home_score > away_score
    )
    draw = math.fsum(row[score] for score, row in enumerate(matrix))
    away = math.fsum(
        probability
        for home_score, row in enumerate(matrix)
        for away_score, probability in enumerate(row)
        if home_score < away_score
    )
    btts_yes = math.fsum(
        probability
        for home_score, row in enumerate(matrix)
        for away_score, probability in enumerate(row)
        if home_score >= 1 and away_score >= 1
    )
    over_2_5 = math.fsum(
        probability
        for home_score, row in enumerate(matrix)
        for away_score, probability in enumerate(row)
        if home_score + away_score >= 3
    )
    return (
        OneXTwoProbabilities(home=home, draw=draw, away=away),
        BinaryMarketProbabilities(yes=btts_yes, no=1 - btts_yes),
        BinaryMarketProbabilities(yes=over_2_5, no=1 - over_2_5),
    )


def infer_goal_model(
    model_input: GoalModelInput,
    *,
    variant: GoalModelVariant = GoalModelVariant.DIXON_COLES,
    configuration: GoalModelConfiguration = GoalModelConfiguration(),
) -> ModelInference:
    """Produce raw coherent score probabilities with no external side effects."""

    _validate_configuration(configuration)
    validation = _validate_input(model_input, configuration)
    if not validation.eligible:
        return ModelInference(None, validation)

    intensities = _intensities(model_input)
    if intensities is None:
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.NONFINITE_INTENSITY,
                "canonical eta/lambda equations produced a non-finite or non-positive intensity",
            ),
        )
    lambda_home, lambda_away = intensities
    if configuration.block_extreme_intensity and max(lambda_home, lambda_away) > (
        configuration.maximum_supported_intensity
    ):
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.EXTREME_INTENSITY,
                "predicted intensity exceeds the versioned M5 support guardrail",
            ),
        )

    grid = _adaptive_poisson_grid(lambda_home, lambda_away, configuration)
    if grid is None:
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.TAIL_TOLERANCE_FAILURE,
                "score-grid maximum cannot satisfy the configured omitted-tail tolerance",
            ),
        )
    score_grid_max, home, away, omitted_joint_tail = grid
    matrix, matrix_status = _score_matrix(
        home,
        away,
        lambda_home,
        lambda_away,
        variant,
        model_input.dixon_coles_rho,
    )
    if not matrix_status.eligible:
        return ModelInference(None, matrix_status)

    raw_mass = math.fsum(probability for row in matrix for probability in row)
    if not _is_finite_number(raw_mass) or raw_mass <= 0:
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.NORMALIZATION_FAILURE,
                "raw score matrix has non-positive or non-finite probability mass",
            ),
        )
    normalised = tuple(tuple(probability / raw_mass for probability in row) for row in matrix)
    normalization_residual = abs(
        1.0 - math.fsum(probability for row in normalised for probability in row)
    )
    if normalization_residual > configuration.probability_sum_tolerance:
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.NORMALIZATION_FAILURE,
                "normalised score matrix exceeds the configured probability-sum tolerance",
            ),
        )

    one_x_two, btts, over_under_2_5 = _derive_markets(normalised)
    coherence = (
        abs(one_x_two.home + one_x_two.draw + one_x_two.away - 1.0),
        abs(btts.yes + btts.no - 1.0),
        abs(over_under_2_5.yes + over_under_2_5.no - 1.0),
    )
    if max(coherence) > configuration.probability_sum_tolerance:
        return ModelInference(
            None,
            ModelEligibility(
                ModelDiagnosticCode.NORMALIZATION_FAILURE,
                "score-derived market probabilities are incoherent",
            ),
        )

    return ModelInference(
        GoalModelResult(
            variant=variant,
            model_specification_version=model_input.model_specification_version,
            configuration_version=configuration.version,
            data_class=model_input.data_class,
            lambda_home=lambda_home,
            lambda_away=lambda_away,
            dixon_coles_rho=model_input.dixon_coles_rho,
            score_grid_max=score_grid_max,
            joint_score_probabilities=normalised,
            omitted_joint_tail_probability=omitted_joint_tail,
            raw_grid_probability_mass=raw_mass,
            raw_grid_mass_residual=abs(1.0 - raw_mass),
            normalization_residual=normalization_residual,
            one_x_two=one_x_two,
            btts=btts,
            over_under_2_5=over_under_2_5,
        ),
        ModelEligibility(ModelDiagnosticCode.OK, "raw goal-model inference is valid"),
    )
