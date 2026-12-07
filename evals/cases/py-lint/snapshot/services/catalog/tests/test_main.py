from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_list_products():
    response = client.get("/products")
    assert response.status_code == 200
    products = response.json()
    assert [p["id"] for p in products] == [1, 2, 3]
    assert set(products[0]) == {"id", "name", "price_cents"}
