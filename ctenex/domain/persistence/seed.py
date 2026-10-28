from datetime import datetime
from decimal import Decimal

from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import Commodity, DeliveryPeriod
from ctenex.domain.persistence.tables import ContractRow, Country, Currency, Unit


def build_countries() -> list[Country]:
    """Fresh (transient) entities for every country a contract is delivered in."""
    return [
        Country(country_id="GB", name="United Kingdom"),
        Country(country_id="DE", name="Germany"),
    ]


def build_units() -> list[Unit]:
    """Fresh (transient) entities for every unit a contract's quantity is in."""
    return [Unit(unit_id="MW", name="Megawatt")]


def build_currencies() -> list[Currency]:
    """Fresh (transient) entities for every currency a contract's price is in."""
    return [
        Currency(currency_id="GBP", name="Pound sterling"),
        Currency(currency_id="EUR", name="Euro"),
    ]


def build_contracts() -> list[ContractRow]:
    """Fresh (transient) entities for every supported contract.

    Single source for the DB seed and the in-memory registry; a new list per
    call because an entity added to a session cannot be shared. The contracts
    differ in tick size, contract size and delivery period, so validation is
    exercised against more than one set of rules.
    """
    return [
        ContractRow(
            contract_id=ContractCode.UK_BL_MAR_25,
            tick_size=Decimal("0.01"),
            contract_size=Decimal("1"),
            location="GB",
            quantity_unit="MW",
            currency="GBP",
            commodity=Commodity.POWER,
            delivery_period=DeliveryPeriod.MONTHLY,
            start_date=datetime(2025, 3, 1),
            end_date=datetime(2025, 3, 31),
        ),
        ContractRow(
            contract_id=ContractCode.DE_BL_MAR_25,
            tick_size=Decimal("0.05"),
            contract_size=Decimal("1"),
            location="DE",
            quantity_unit="MW",
            currency="EUR",
            commodity=Commodity.POWER,
            delivery_period=DeliveryPeriod.MONTHLY,
            start_date=datetime(2025, 3, 1),
            end_date=datetime(2025, 3, 31),
        ),
        ContractRow(
            contract_id=ContractCode.UK_BL_Q2_25,
            tick_size=Decimal("0.01"),
            contract_size=Decimal("5"),
            location="GB",
            quantity_unit="MW",
            currency="GBP",
            commodity=Commodity.POWER,
            delivery_period=DeliveryPeriod.QUARTERLY,
            start_date=datetime(2025, 4, 1),
            end_date=datetime(2025, 6, 30),
        ),
    ]
