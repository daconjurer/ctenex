from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pytest
from pydantic import ValidationError

from ctenex.domain.engine.models import ContractId, Trade

GENERATED_AT = datetime(2025, 3, 1, tzinfo=UTC)


class TestTrade:
    def test_trade_creation(self):
        trade = Trade(
            contract_id=ContractId("UK-POWER-MAR-2025"),
            sequence=4,
            fill=1,
            buy_order_id=4,
            sell_order_id=1,
            price=Decimal("152.25"),
            quantity=Decimal("3.0"),
            generated_at=GENERATED_AT,
        )

        assert trade.contract_id == "UK-POWER-MAR-2025"
        assert (trade.sequence, trade.fill) == (4, 1)
        assert (trade.buy_order_id, trade.sell_order_id) == (4, 1)
        assert trade.price == Decimal("152.25")
        assert trade.quantity == Decimal("3.0")
        assert trade.generated_at == GENERATED_AT

    def test_a_mistyped_field_is_rejected(self):
        with pytest.raises(ValidationError, match="price"):
            Trade(
                contract_id=ContractId("UK-POWER-MAR-2025"),
                sequence=4,
                fill=1,
                buy_order_id=4,
                sell_order_id=1,
                price=cast(Any, "not a price"),
                quantity=Decimal("3.0"),
                generated_at=GENERATED_AT,
            )
