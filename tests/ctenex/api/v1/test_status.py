from fastapi.testclient import TestClient


class TestStatusController:
    def setup_method(self):
        self.url = "/status"

    # GET /status

    def test_get_status(
        self,
        client: TestClient,
    ):
        # test
        response = client.get(
            url=self.url,
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert payload["status"] == "OK"
