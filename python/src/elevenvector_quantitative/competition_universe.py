"""Versioned, fail-closed canonical football universe for ElevenVector.

The registry defines product scope independently from current provider quota.
Only exact, audited provider identities can become active competitions.  A
catalogue row that is not explicitly mapped or safely excluded remains
``REVIEW_REQUIRED`` and cannot drive fixture discovery.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from psycopg.types.json import Jsonb

from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration
from .identity import IdentityResolutionState, ProviderEntityType
from .persistence import ProviderMappingWrite, write_provider_mapping

REGISTRY_VERSION = "canonical-football-universe-v1.1.0"
CATALOGUE_AUDIT_VERSION = "highlightly-catalogue-2026-partial-resumable-v1.1.0"
ACTIVE_SEASON = 2026
PROVIDER = "highlightly"


@dataclass(frozen=True)
class CompetitionTarget:
    canonical_name: str
    association_code: str
    tier: int
    highlightly_league_id: str
    history_offset: int | None = None
    provider_name: str | None = None
    country: str = ""
    confederation: str = "UEFA"
    active_season: int = ACTIVE_SEASON
    available_seasons: tuple[int, ...] = ()
    registry_status: str = "ACTIVE"
    classification_reason: str = "EXACT_EXPLICIT_CANONICAL_MAPPING"
    confidence: Decimal = Decimal("1.0000")
    product_enabled: bool = True
    fixture_discovery_enabled: bool = True
    history_enabled: bool = True
    model_eligible: bool = True
    market_eligible: bool = False

    @property
    def expected_provider_name(self) -> str:
        return self.provider_name or self.canonical_name

    @property
    def canonical_competition_id(self) -> UUID:
        key = f"{REGISTRY_VERSION}:{self.association_code}:{self.tier}:{self.canonical_name}"
        return uuid5(NAMESPACE_URL, key)


@dataclass(frozen=True)
class CountryTarget:
    country: str
    country_code: str
    confederation: str
    tier_one_status: str
    tier_two_status: str
    reason: str


@dataclass(frozen=True)
class CatalogueClassification:
    status: str
    competition_class: str
    tier: int | None
    eligibility_reason: str
    confidence: Decimal


def _seasons(start: int = 2019, end: int = ACTIVE_SEASON) -> tuple[int, ...]:
    return tuple(range(start, end + 1))


def _competition(
    canonical_name: str,
    code: str,
    country: str,
    tier: int,
    provider_id: str,
    *,
    provider_name: str | None = None,
    confederation: str = "UEFA",
    seasons: tuple[int, ...] = _seasons(),
    history_offset: int | None = None,
    market_eligible: bool = False,
    registry_status: str = "ACTIVE",
    reason: str = "EXACT_AUDITED_PROVIDER_ID_NAME_COUNTRY_AND_SEASON",
) -> CompetitionTarget:
    active = registry_status == "ACTIVE"
    return CompetitionTarget(
        canonical_name,
        code,
        tier,
        provider_id,
        history_offset,
        provider_name,
        country,
        confederation,
        ACTIVE_SEASON,
        seasons,
        registry_status,
        reason,
        Decimal("1.0000") if active else Decimal("0.7500"),
        active,
        active,
        active,
        active,
        market_eligible if active else False,
    )


# Exact identities from the governed 2026 catalogue page plus previously
# retained exact K League 1 and Super Lig catalogue evidence. Provider names
# are separate from globally unique product names where the source name is
# ambiguous (for example, Scotland Championship and China Super League).
COMPETITIONS: tuple[CompetitionTarget, ...] = (
    _competition("Premier League", "GB-ENG", "England", 1, "33973"),
    _competition(
        "Championship", "GB-ENG", "England", 2, "34824", history_offset=0, market_eligible=True
    ),
    _competition("Ligue 1", "FR", "France", 1, "52695"),
    _competition("Ligue 2", "FR", "France", 2, "53546", history_offset=100, market_eligible=True),
    _competition("Bundesliga", "DE", "Germany", 1, "67162"),
    _competition(
        "2. Bundesliga", "DE", "Germany", 2, "68013", history_offset=100, market_eligible=True
    ),
    _competition("Eredivisie", "NL", "Netherlands", 1, "75672"),
    _competition("Eerste Divisie", "NL", "Netherlands", 2, "76523"),
    _competition("Primeira Liga", "PT", "Portugal", 1, "80778"),
    _competition("Liga Portugal 2", "PT", "Portugal", 2, "81629"),
    _competition(
        "Eliteserien", "NO", "Norway", 1, "88437", seasons=_seasons(2020), history_offset=100
    ),
    _competition(
        "Norwegian First Division",
        "NO",
        "Norway",
        2,
        "89288",
        provider_name="First Division",
        seasons=_seasons(2020),
    ),
    _competition("Ekstraklasa", "PL", "Poland", 1, "90990"),
    _competition("I Liga", "PL", "Poland", 2, "91841"),
    _competition("Allsvenskan", "SE", "Sweden", 1, "96947", seasons=_seasons(2020)),
    _competition("Superettan", "SE", "Sweden", 2, "97798", seasons=_seasons(2020)),
    _competition(
        "Belarusian Premier League",
        "BY",
        "Belarus",
        1,
        "99500",
        provider_name="Premier League",
        seasons=_seasons(2020),
    ),
    _competition("Pershaya Liga", "BY", "Belarus", 2, "100351", seasons=_seasons(2020)),
    _competition("Danish Superliga", "DK", "Denmark", 1, "102053", provider_name="Superliga"),
    _competition("Danish 1st Division", "DK", "Denmark", 2, "102904", provider_name="1st Division"),
    _competition("Serie A", "IT", "Italy", 1, "115669"),
    _competition("Serie B", "IT", "Italy", 2, "116520"),
    _competition("La Liga", "ES", "Spain", 1, "119924"),
    _competition(
        "Segunda Division",
        "ES",
        "Spain",
        2,
        "120775",
        provider_name="Segunda División",
        seasons=_seasons(2020),
    ),
    _competition("Jupiler Pro League", "BE", "Belgium", 1, "123328", seasons=_seasons(2020)),
    _competition("Challenger Pro League", "BE", "Belgium", 2, "124179"),
    _competition(
        "Urvalsdeild",
        "IS",
        "Iceland",
        1,
        "140348",
        provider_name="Úrvalsdeild",
        seasons=_seasons(2020),
    ),
    _competition(
        "Icelandic 1. Deild",
        "IS",
        "Iceland",
        2,
        "141199",
        provider_name="1. Deild",
        seasons=_seasons(2020),
    ),
    _competition(
        "Bulgarian First League", "BG", "Bulgaria", 1, "147156", provider_name="First League"
    ),
    _competition(
        "Bulgarian Second League", "BG", "Bulgaria", 2, "148007", provider_name="Second League"
    ),
    _competition(
        "Scottish Premiership",
        "GB-SCT",
        "Scotland",
        1,
        "153113",
        provider_name="Premiership",
        seasons=_seasons(2020),
    ),
    _competition(
        "Scottish Championship", "GB-SCT", "Scotland", 2, "153964", provider_name="Championship"
    ),
    _competition("Super Lig", "TR", "Turkey", 1, "173537", provider_name="Süper Lig"),
    _competition(
        "Brazil Serie A",
        "BR",
        "Brazil",
        1,
        "61205",
        provider_name="Serie A",
        confederation="CONMEBOL",
        seasons=_seasons(2020),
    ),
    _competition(
        "Liga Profesional Argentina",
        "AR",
        "Argentina",
        1,
        "109712",
        confederation="CONMEBOL",
        seasons=_seasons(2020),
    ),
    _competition(
        "J1 League",
        "JP",
        "Japan",
        1,
        "84182",
        confederation="AFC",
        seasons=tuple(range(2020, 2028)),
    ),
    _competition(
        "K League 1",
        "KR",
        "South Korea",
        1,
        "249276",
        confederation="AFC",
        seasons=_seasons(2020),
        history_offset=0,
    ),
    _competition(
        "Chinese Super League",
        "CN",
        "China",
        1,
        "144603",
        provider_name="Super League",
        confederation="AFC",
        seasons=_seasons(2020),
    ),
    _competition(
        "Cymru Premier",
        "WLS",
        "Wales",
        1,
        "94394",
        provider_name="Premier League",
        registry_status="REVIEW_REQUIRED",
        reason="PROFESSIONAL_STATUS_NOT_CONFIRMED",
    ),
    _competition(
        "FAW Championship",
        "WLS",
        "Wales",
        2,
        "95245",
        registry_status="REVIEW_REQUIRED",
        reason="PROFESSIONAL_STATUS_NOT_CONFIRMED",
    ),
)

ACTIVE_COMPETITIONS = tuple(item for item in COMPETITIONS if item.registry_status == "ACTIVE")
REVIEW_REQUIRED_COMPETITIONS = tuple(
    item for item in COMPETITIONS if item.registry_status == "REVIEW_REQUIRED"
)
TARGET_BY_PROVIDER_ID = {item.highlightly_league_id: item for item in ACTIVE_COMPETITIONS}
ACTIVE_COMPETITION_NAMES = tuple(item.canonical_name for item in ACTIVE_COMPETITIONS)


_ACTIVE_CODES = {item.association_code for item in ACTIVE_COMPETITIONS}
_ACTIVE_T2_CODES = {item.association_code for item in ACTIVE_COMPETITIONS if item.tier == 2}
_REVIEW_CODES = {item.association_code for item in REVIEW_REQUIRED_COMPETITIONS}


def _country_target(country: str, code: str, confederation: str = "UEFA") -> CountryTarget:
    if code in _REVIEW_CODES:
        return CountryTarget(
            country,
            code,
            confederation,
            "REVIEW_REQUIRED",
            "REVIEW_REQUIRED",
            "PROFESSIONAL_STATUS_NOT_CONFIRMED",
        )
    t1 = "ACTIVE" if code in _ACTIVE_CODES else "CATALOGUE_EVIDENCE_PENDING"
    if confederation == "UEFA":
        t2 = "ACTIVE" if code in _ACTIVE_T2_CODES else "CATALOGUE_EVIDENCE_PENDING"
    else:
        t2 = "NO_T2_IDENTIFIED"
    if t1 == "ACTIVE" and t2 == "CATALOGUE_EVIDENCE_PENDING":
        reason = "TIER_ONE_EXACT_TIER_TWO_CATALOGUE_EVIDENCE_PENDING"
    elif t1 == "ACTIVE":
        reason = "EXACT_AUDITED_CURRENT_SEASON_PROVIDER_MAPPING"
    else:
        reason = "CATALOGUE_PAGE_NOT_YET_ACQUIRED_WITHIN_FREE_RESERVE"
    return CountryTarget(country, code, confederation, t1, t2, reason)


EUROPE_COUNTRIES: tuple[CountryTarget, ...] = tuple(
    _country_target(country, code)
    for country, code in (
        ("Albania", "AL"),
        ("Andorra", "AD"),
        ("Armenia", "AM"),
        ("Austria", "AT"),
        ("Azerbaijan", "AZ"),
        ("Belarus", "BY"),
        ("Belgium", "BE"),
        ("Bosnia and Herzegovina", "BA"),
        ("Bulgaria", "BG"),
        ("Croatia", "HR"),
        ("Cyprus", "CY"),
        ("Czechia", "CZ"),
        ("Denmark", "DK"),
        ("England", "GB-ENG"),
        ("Estonia", "EE"),
        ("Faroe Islands", "FO"),
        ("Finland", "FI"),
        ("France", "FR"),
        ("Georgia", "GE"),
        ("Germany", "DE"),
        ("Gibraltar", "GI"),
        ("Greece", "GR"),
        ("Hungary", "HU"),
        ("Iceland", "IS"),
        ("Israel", "IL"),
        ("Italy", "IT"),
        ("Kazakhstan", "KZ"),
        ("Kosovo", "XK"),
        ("Latvia", "LV"),
        ("Liechtenstein", "LI"),
        ("Lithuania", "LT"),
        ("Luxembourg", "LU"),
        ("Malta", "MT"),
        ("Moldova", "MD"),
        ("Montenegro", "ME"),
        ("Netherlands", "NL"),
        ("North Macedonia", "MK"),
        ("Northern Ireland", "GB-NIR"),
        ("Norway", "NO"),
        ("Poland", "PL"),
        ("Portugal", "PT"),
        ("Republic of Ireland", "IE"),
        ("Romania", "RO"),
        ("Russia", "RU"),
        ("San Marino", "SM"),
        ("Scotland", "GB-SCT"),
        ("Serbia", "RS"),
        ("Slovakia", "SK"),
        ("Slovenia", "SI"),
        ("Spain", "ES"),
        ("Sweden", "SE"),
        ("Switzerland", "CH"),
        ("Turkey", "TR"),
        ("Ukraine", "UA"),
        ("Wales", "WLS"),
    )
)

SOUTH_AMERICA_COUNTRIES: tuple[CountryTarget, ...] = tuple(
    _country_target(country, code, "CONMEBOL")
    for country, code in (
        ("Argentina", "AR"),
        ("Bolivia", "BO"),
        ("Brazil", "BR"),
        ("Chile", "CL"),
        ("Colombia", "CO"),
        ("Ecuador", "EC"),
        ("Paraguay", "PY"),
        ("Peru", "PE"),
        ("Uruguay", "UY"),
        ("Venezuela", "VE"),
    )
)

SPECIAL_COUNTRIES: tuple[CountryTarget, ...] = tuple(
    _country_target(country, code, confederation)
    for country, code, confederation in (
        ("United States", "US", "CONCACAF"),
        ("Japan", "JP", "AFC"),
        ("South Korea", "KR", "AFC"),
        ("China", "CN", "AFC"),
    )
)

COUNTRIES = EUROPE_COUNTRIES + SOUTH_AMERICA_COUNTRIES + SPECIAL_COUNTRIES


# Exact audited lower-tier rows. Unknown rows are never inferred into scope.
EXPLICIT_EXCLUSIONS = {
    "35675": "TIER_3_PLUS",
    "36526": "TIER_3_PLUS",
    "37377": "TIER_3_PLUS",
    "64609": "TIER_3_PLUS",
    "68864": "TIER_3_PLUS",
    "104606": "TIER_3_PLUS",
    "113116": "TIER_3_PLUS",
    "114818": "TIER_3_PLUS",
    "145454": "OUT_OF_SCOPE_ASIA_TIER_2",
    "156517": "TIER_3_PLUS",
}


def classify_catalogue_candidate(candidate: dict[str, Any]) -> CatalogueClassification:
    """Classify one provider row without fuzzy inclusion."""

    provider_id = str(candidate.get("id", ""))
    name = str(candidate.get("name", "")).strip()
    country = candidate.get("country")
    country_code = str(country.get("code", "")) if isinstance(country, dict) else ""
    seasons = candidate.get("seasons")
    available = {
        int(item["season"])
        for item in seasons or []
        if isinstance(item, dict) and isinstance(item.get("season"), int)
    }
    target = next(
        (item for item in COMPETITIONS if item.highlightly_league_id == provider_id), None
    )
    if target is not None:
        if (
            name != target.expected_provider_name
            or country_code != target.association_code
            or target.active_season not in available
        ):
            return CatalogueClassification(
                "REVIEW_REQUIRED",
                "UNKNOWN",
                None,
                "EXACT_MAPPING_METADATA_MISMATCH",
                Decimal("0.0000"),
            )
        return CatalogueClassification(
            target.registry_status,
            "DOMESTIC_LEAGUE",
            target.tier,
            target.classification_reason,
            target.confidence,
        )
    if provider_id in EXPLICIT_EXCLUSIONS:
        return CatalogueClassification(
            "EXCLUDED",
            "DOMESTIC_LEAGUE",
            None,
            EXPLICIT_EXCLUSIONS[provider_id],
            Decimal("1.0000"),
        )
    normalized = name.casefold()
    if country_code == "World":
        reason = "CONTINENTAL_OR_INTERNATIONAL"
    elif "friendl" in normalized:
        reason = "FRIENDLY"
    elif any(token in normalized for token in ("women", "feminine", "femenina", "wsl")):
        reason = "WOMEN"
    elif any(token in normalized for token in ("u21", "u23", "youth", "development")):
        reason = "YOUTH_OR_RESERVE"
    elif any(
        token in normalized
        for token in (" cup", "cup ", "cupen", "pokal", "copa", "taça", "trophy", "shield", "beker")
    ):
        reason = "CUP"
    else:
        return CatalogueClassification(
            "REVIEW_REQUIRED", "UNKNOWN", None, "NO_EXPLICIT_CANONICAL_MAPPING", Decimal("0.0000")
        )
    return CatalogueClassification("EXCLUDED", "OTHER", None, reason, Decimal("1.0000"))


def validate_registry() -> None:
    ids = [item.canonical_competition_id for item in COMPETITIONS]
    provider_ids = [item.highlightly_league_id for item in COMPETITIONS]
    if len(ids) != len(set(ids)):
        raise ValueError("canonical competition IDs are not unique")
    if len(provider_ids) != len(set(provider_ids)):
        raise ValueError("provider competition IDs are not unique")
    for item in ACTIVE_COMPETITIONS:
        if item.active_season not in item.available_seasons:
            raise ValueError(f"active season is not audited for {item.canonical_name}")
        if not all(
            (
                item.product_enabled,
                item.fixture_discovery_enabled,
                item.history_enabled,
                item.model_eligible,
            )
        ):
            raise ValueError(f"active competition flags are incomplete for {item.canonical_name}")


def _mapping(
    connection: psycopg.Connection[Any],
    *,
    entity_type: ProviderEntityType,
    provider_id: str,
    canonical_id: UUID,
    evidence: dict[str, object],
) -> None:
    row = connection.execute(
        """SELECT id, competition_id, competition_season_id, mapping_state
             FROM provider_entity_mappings
            WHERE provider = %s AND entity_type = %s AND provider_entity_id = %s
              AND valid_to IS NULL""",
        (PROVIDER, entity_type.value, provider_id),
    ).fetchone()
    target_index = 1 if entity_type is ProviderEntityType.COMPETITION else 2
    if row:
        if row[target_index] != canonical_id or row[3] not in {
            "VERIFIED",
            "AUTO_HIGH_CONFIDENCE",
            "AUTO_PROVISIONAL",
        }:
            raise ValueError(f"provider identity conflict for {entity_type.value}:{provider_id}")
        connection.execute(
            """UPDATE provider_entity_mappings
                  SET mapping_state = 'VERIFIED', confidence = 1,
                      mapping_version = %s, evidence = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s""",
            (REGISTRY_VERSION, Jsonb(evidence), row[0]),
        )
        return
    result = write_provider_mapping(
        connection,
        ProviderMappingWrite(
            provider=PROVIDER,
            entity_type=entity_type,
            provider_entity_id=provider_id,
            state=IdentityResolutionState.VERIFIED,
            mapping_version=REGISTRY_VERSION,
            canonical_entity_id=canonical_id,
            confidence=Decimal("1.0000"),
            evidence=evidence,
        ),
    )
    if result.mapping_id is None:
        raise ValueError(f"provider mapping was not persisted for {provider_id}")


def sync_registry(connection: psycopg.Connection[Any]) -> dict[str, object]:
    """Persist the code registry and exact provider mappings transactionally."""

    validate_registry()
    with connection.transaction():
        for country in COUNTRIES:
            connection.execute(
                """INSERT INTO canonical_country_registry (
                       registry_version, country_name, country_code, confederation,
                       tier_one_status, tier_two_status, status_reason, audited_at
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (registry_version, country_code) DO UPDATE SET
                     country_name=EXCLUDED.country_name,
                     confederation=EXCLUDED.confederation,
                     tier_one_status=EXCLUDED.tier_one_status,
                     tier_two_status=EXCLUDED.tier_two_status,
                     status_reason=EXCLUDED.status_reason,
                     audited_at=EXCLUDED.audited_at""",
                (
                    REGISTRY_VERSION,
                    country.country,
                    country.country_code,
                    country.confederation,
                    country.tier_one_status,
                    country.tier_two_status,
                    country.reason,
                    datetime.now(UTC),
                ),
            )
        for target in COMPETITIONS:
            coverage_status = "ACTIVE" if target.registry_status == "ACTIVE" else "UNSUPPORTED"
            row = connection.execute(
                """SELECT id FROM competitions
                    WHERE canonical_name=%s AND association_code=%s
                      AND competition_type='DOMESTIC_LEAGUE' AND tier=%s
                    ORDER BY created_at LIMIT 1""",
                (target.canonical_name, target.association_code, target.tier),
            ).fetchone()
            competition_id = (
                row[0]
                if row
                else connection.execute(
                    """INSERT INTO competitions (
                       canonical_name,association_code,competition_type,tier,
                       coverage_status,is_official
                   ) VALUES (%s,%s,'DOMESTIC_LEAGUE',%s,%s,TRUE) RETURNING id""",
                    (target.canonical_name, target.association_code, target.tier, coverage_status),
                ).fetchone()[0]
            )
            connection.execute(
                """UPDATE competitions SET coverage_status=%s,is_official=TRUE,
                          updated_at=CURRENT_TIMESTAMP WHERE id=%s""",
                (coverage_status, competition_id),
            )
            season = connection.execute(
                """INSERT INTO competition_seasons (competition_id,season_label,format_metadata)
                   VALUES (%s,%s,%s)
                   ON CONFLICT (competition_id,season_label) DO UPDATE SET
                     format_metadata=EXCLUDED.format_metadata,updated_at=CURRENT_TIMESTAMP
                   RETURNING id""",
                (
                    competition_id,
                    str(target.active_season),
                    Jsonb(
                        {
                            "registry_version": REGISTRY_VERSION,
                            "provider_seasons": target.available_seasons,
                        }
                    ),
                ),
            ).fetchone()
            season_id = season[0]
            _mapping(
                connection,
                entity_type=ProviderEntityType.COMPETITION,
                provider_id=target.highlightly_league_id,
                canonical_id=competition_id,
                evidence={
                    "registry_version": REGISTRY_VERSION,
                    "catalogue_audit_version": CATALOGUE_AUDIT_VERSION,
                    "provider_name": target.expected_provider_name,
                    "country_code": target.association_code,
                    "available_seasons": target.available_seasons,
                    "classification_reason": target.classification_reason,
                },
            )
            _mapping(
                connection,
                entity_type=ProviderEntityType.COMPETITION_SEASON,
                provider_id=f"{target.highlightly_league_id}:{target.active_season}",
                canonical_id=season_id,
                evidence={"registry_version": REGISTRY_VERSION, "season": target.active_season},
            )
            connection.execute(
                """INSERT INTO canonical_competition_registry (
                       registry_version,registry_competition_id,competition_id,
                       canonical_name,provider_name,country_name,country_code,
                       confederation,tier,provider,provider_competition_id,
                       active_season,available_seasons,competition_class,
                       registry_status,classification_reason,confidence,
                       product_enabled,fixture_discovery_enabled,history_enabled,
                       model_eligible,market_eligible,audited_at
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                             'DOMESTIC_LEAGUE',%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (registry_version,registry_competition_id) DO UPDATE SET
                     competition_id=EXCLUDED.competition_id,
                     canonical_name=EXCLUDED.canonical_name,
                     provider_name=EXCLUDED.provider_name,
                     country_name=EXCLUDED.country_name,
                     country_code=EXCLUDED.country_code,
                     confederation=EXCLUDED.confederation,
                     tier=EXCLUDED.tier,
                     provider=EXCLUDED.provider,
                     provider_competition_id=EXCLUDED.provider_competition_id,
                     active_season=EXCLUDED.active_season,
                     available_seasons=EXCLUDED.available_seasons,
                     registry_status=EXCLUDED.registry_status,
                     classification_reason=EXCLUDED.classification_reason,
                     confidence=EXCLUDED.confidence,
                     product_enabled=EXCLUDED.product_enabled,
                     fixture_discovery_enabled=EXCLUDED.fixture_discovery_enabled,
                     history_enabled=EXCLUDED.history_enabled,
                     model_eligible=EXCLUDED.model_eligible,
                     market_eligible=EXCLUDED.market_eligible,
                     audited_at=EXCLUDED.audited_at,
                     updated_at=CURRENT_TIMESTAMP""",
                (
                    REGISTRY_VERSION,
                    target.canonical_competition_id,
                    competition_id,
                    target.canonical_name,
                    target.expected_provider_name,
                    target.country,
                    target.association_code,
                    target.confederation,
                    target.tier,
                    PROVIDER,
                    target.highlightly_league_id,
                    target.active_season,
                    list(target.available_seasons),
                    target.registry_status,
                    target.classification_reason,
                    target.confidence,
                    target.product_enabled,
                    target.fixture_discovery_enabled,
                    target.history_enabled,
                    target.model_eligible,
                    target.market_eligible,
                    datetime.now(UTC),
                ),
            )
    return registry_report()


def registry_report() -> dict[str, object]:
    return {
        "registry_version": REGISTRY_VERSION,
        "catalogue_audit_version": CATALOGUE_AUDIT_VERSION,
        "countries": len(COUNTRIES),
        "active_competitions": len(ACTIVE_COMPETITIONS),
        "europe_t1": sum(
            item.confederation == "UEFA" and item.tier == 1 for item in ACTIVE_COMPETITIONS
        ),
        "europe_t2": sum(
            item.confederation == "UEFA" and item.tier == 2 for item in ACTIVE_COMPETITIONS
        ),
        "south_america_t1": sum(
            item.confederation == "CONMEBOL" and item.tier == 1 for item in ACTIVE_COMPETITIONS
        ),
        "special": {
            name: next(
                (item.registry_status for item in COMPETITIONS if item.canonical_name == name),
                "CATALOGUE_EVIDENCE_PENDING",
            )
            for name in ("MLS", "J1 League", "K League 1", "Chinese Super League")
        },
        "review_required": [item.canonical_name for item in REVIEW_REQUIRED_COMPETITIONS],
        "provider_unavailable_countries": [
            item.country for item in COUNTRIES if item.tier_one_status == "PROVIDER_UNAVAILABLE"
        ],
        "catalogue_evidence_pending_countries": [
            item.country
            for item in COUNTRIES
            if item.tier_one_status == "CATALOGUE_EVIDENCE_PENDING"
            or item.tier_two_status == "CATALOGUE_EVIDENCE_PENDING"
        ],
        "target_associations": len(COUNTRIES),
        "catalogue_completion_state": "PARTIAL_RESUMABLE",
        "cost_gbp": "0.00",
    }


def _environment() -> dict[str, str]:
    values = load_local_environment()
    production = Path.cwd() / ".vercel" / ".env.production.local"
    if production.is_file():
        values = {**load_local_environment(production), **values}
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "sync"))
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    args = parser.parse_args(argv)
    validate_registry()
    if args.command == "plan":
        print(json.dumps(registry_report(), indent=2, sort_keys=True))
        return 0
    values = _environment()
    database_url = values.get("DATABASE_URL_UNPOOLED") or values.get("DATABASE_URL")
    if not database_url:
        print(json.dumps({"status": "BLOCKED", "reason": "database is not configured"}))
        return 1
    require_safe_migration(
        database_url,
        args.environment,
        allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
    )
    try:
        with psycopg.connect(database_url) as connection:
            report = sync_registry(connection)
    except (ValueError, psycopg.Error):
        print(json.dumps({"status": "FAILED", "reason": "registry persistence failed"}))
        return 1
    print(json.dumps({"status": "SYNCED", **report}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
