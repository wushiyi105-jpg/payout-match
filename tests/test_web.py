from fastapi.testclient import TestClient

from payout_match.iface.config import PRODUCT
from payout_match.iface.web import app


def test_landing_and_workbench():
    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert 'Payout Match' in home.text
    assert "真实样例的结果" in home.text
    assert client.get("/app").status_code == 200


def test_run_detail_export_and_settings():
    client = TestClient(app)
    response = client.post("/app/run", data=PRODUCT["sample"], follow_redirects=False)
    assert response.status_code == 303
    url = response.headers["location"]
    assert client.get(url).status_code == 200
    assert client.get(url + ".csv").status_code == 200
    assert client.get(url + ".md").status_code == 200
    assert client.get("/app/me").status_code == 200
    assert client.get("/app/settings").status_code == 200


def test_bad_input_returns_form_error():
    client = TestClient(app)
    response = client.post("/app/run", data={f["name"]: "" for f in PRODUCT["fields"]})
    assert response.status_code == 400
    assert "alert" in response.text
