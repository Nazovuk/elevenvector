from elevenvector_quantitative import __version__
from elevenvector_quantitative.foundation import (
    load_foundation_version_manifest,
    stable_fingerprint,
)


def test_package_exposes_a_version() -> None:
    assert __version__ == "0.1.0"


def test_stable_fingerprint_is_independent_of_mapping_order() -> None:
    assert stable_fingerprint({"alpha": 1, "beta": [2, 3]}) == stable_fingerprint(
        {"beta": [2, 3], "alpha": 1}
    )


def test_shared_foundation_version_manifest_is_available_to_python() -> None:
    assert load_foundation_version_manifest()["foundation_version"] == "m0-v1.0.0"
