from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from ctenex.api.main import app
from ctenex.domain.contracts import ContractCode


def test_mounted_stateful_app_lifespan_runs():
    with TestClient(app) as client:
        response = client.post(
            "/v1/stateful/orders",
            json={
                "contract_id": ContractCode.UK_BL_MAR_25,
                "trader_id": str(uuid4()),
                "side": "buy",
                "type": "limit",
                "price": str(Decimal("100.00")),
                "quantity": str(Decimal("10.00")),
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "open"
