from datetime import datetime
from decimal import Decimal

from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import Commodity, DeliveryPeriod
from ctenex.domain.persistence.tables import ContractRow


def build_contracts() -> list[ContractRow]:
    """Fresh (transient) entities for every supported contract.

    Single source for the DB seed and the in-memory registry; a new list per
    call because an entity added to a session cannot be shared.
    """
    return [
        ContractRow(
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
