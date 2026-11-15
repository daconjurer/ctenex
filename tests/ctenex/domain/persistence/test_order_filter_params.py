import warnings
from datetime import datetime

import pytest
from sqlalchemy import select

from ctenex.core.data_access.filter_sort import BaseFilterParams
from ctenex.domain.enums import (
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.persistence.reader import OrderFilterParams
from ctenex.domain.persistence.tables import OrderRow


@pytest.mark.parametrize(
    "field, value, stored",
    [
        ("side", OrderSide.SELL, "sell"),
        ("type", OrderType.MARKET, "market"),
        ("status", OpenOrderStatus.PARTIALLY_FILLED, "partially_filled"),
        ("status", ProcessedOrderStatus.CANCELLED, "cancelled"),
    ],
)
def test_enum_filters_dump_stored_value_without_warnings(field, value, stored):
    # Setup
    params = OrderFilterParams(**{field: value})

    # Test
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        filters = params._get_filters()

    # Validation
    assert filters == {field: stored}
    assert type(filters[field]) is str


def test_enum_filters_accept_raw_strings():
    # Test
    params = OrderFilterParams.model_validate({"side": "buy"})

    # Validation
    assert params._get_filters() == {"side": "buy"}


def test_timestamp_filter_without_its_column_raises():
    # Setup: orders have no `settled_at` column
    class SettledFilter(BaseFilterParams):
        settled_before: datetime | None = None

    params = SettledFilter(settled_before=datetime(2025, 3, 1))

    # Test / Validation
    with pytest.raises(ValueError, match="settled_at"):
        params.apply_to_statement(select(OrderRow), OrderRow)


def test_filter_without_its_column_raises():
    # Setup: orders have no `venue` column
    class VenueFilter(BaseFilterParams):
        venue: str | None = None

    params = VenueFilter(venue="EEX")

    # Test / Validation
    with pytest.raises(ValueError, match="venue"):
        params.apply_to_statement(select(OrderRow), OrderRow)
