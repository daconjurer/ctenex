from datetime import datetime
from decimal import Decimal
from enum import Enum

from ctenex.domain.entities import Commodity, Contract, DeliveryPeriod


class ContractCode(str, Enum):
    UK_BL_MAR_25 = "UK-BL-MAR-25"


def build_contracts() -> list[Contract]:
    """Fresh (transient) entities for every supported contract.

    Single source for the DB seed and the in-memory registry; a new list per
    call because an entity added to a session cannot be shared.
    """
    return [
        Contract(
            contract_id=ContractCode.UK_BL_MAR_25,
            tick_size=Decimal("0.01"),
            contract_size=Decimal("1"),
            location="GB",
            commodity=Commodity.POWER,
            delivery_period=DeliveryPeriod.MONTHLY,
            start_date=datetime(2025, 3, 1),
            end_date=datetime(2025, 3, 31),
        )
    ]
