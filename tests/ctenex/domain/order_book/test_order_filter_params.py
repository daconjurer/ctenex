import warnings

import pytest

from ctenex.domain.entities import (
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.order_book.order.filter_params import OrderFilterParams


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
    params = OrderFilterParams(side="buy")  # type: ignore[arg-type]

    # Validation
    assert params._get_filters() == {"side": "buy"}
