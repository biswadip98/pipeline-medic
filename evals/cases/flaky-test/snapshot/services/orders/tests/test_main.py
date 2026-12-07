import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_product_ids

client = TestClient(app)


@pytest.fixture
def known_products():
    app.dependency_overrides[get_product_ids] = lambda: {1, 2}
    yield
    app.dependency_overrides.clear()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_order(known_products):
    response = client.post("/orders", json={"product_id": 1, "quantity": 2})
    assert response.status_code == 201
    body = response.json()
    assert body["product_id"] == 1
    assert body["quantity"] == 2
    assert body["id"] >= 1


def test_order_is_fast(known_products):
    start = time.perf_counter()
    response = client.post("/orders", json={"product_id": 1})
    assert response.status_code == 201
    assert time.perf_counter() - start < 0.05


def test_unknown_product(known_products):
    response = client.post("/orders", json={"product_id": 99})
    assert response.status_code == 404


def test_invalid_quantity(known_products):
    response = client.post("/orders", json={"product_id": 1, "quantity": 0})
    assert response.status_code == 422


def test_catalog_unavailable(monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "get", refuse)
    response = client.post("/orders", json={"product_id": 1})
    assert response.status_code == 503
