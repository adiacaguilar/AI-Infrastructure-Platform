import pytest
from pydantic import ValidationError

from ai_infra import Resources
from tests.conftest import res


def test_arithmetic_is_exact_and_per_dimension() -> None:
    assert res(1000, 512, 1) + res(500, 512, 0) == res(1500, 1024, 1)
    assert res(1500, 1024, 1) - res(500, 512, 1) == res(1000, 512, 0)


def test_subtraction_below_zero_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _ = res(100) - res(200)


@pytest.mark.parametrize("field", ["cpu_millis", "memory_mib", "gpus"])
def test_negative_values_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        Resources.model_validate({field: -1})


def test_unknown_dimension_rejected() -> None:
    with pytest.raises(ValidationError):
        Resources.model_validate({"tpus": 4})


def test_fits_within_requires_every_dimension() -> None:
    cap = res(1000, 1000, 1)
    assert res(1000, 1000, 1).fits_within(cap)
    assert not res(1001, 1, 0).fits_within(cap)
    assert not res(1, 1, 2).fits_within(cap)


def test_dominant_share_ignores_zero_capacity_dimensions() -> None:
    assert res(500, 250).dominant_share(res(1000, 1000)) == 0.5
    assert res(0, 0, 0).dominant_share(res(0, 0, 0)) == 0.0
    assert res(100, 0, 3).dominant_share(res(1000, 1000, 4)) == 0.75
