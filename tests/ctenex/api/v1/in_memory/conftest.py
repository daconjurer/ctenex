from typing import Iterator

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(client_for_stateful_app: TestClient) -> Iterator[TestClient]:
    yield client_for_stateful_app
