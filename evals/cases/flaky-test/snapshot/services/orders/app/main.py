import os
import random
import time
from itertools import count
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:8001")


class OrderRequest(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1)


class Order(OrderRequest):
    id: int


app = FastAPI(title="orders")
order_ids = count(1)


def get_product_ids() -> set[int]:
    """Fetch the valid product ids from the catalog service."""
    try:
        response = httpx.get(f"{CATALOG_URL}/products", timeout=2.0)
        response.raise_for_status()
        return {product["id"] for product in response.json()}
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail="catalog unavailable") from error


def reserve_stock() -> None:
    """Stand-in for a warehouse call with uneven latency."""
    time.sleep(random.uniform(0, 0.25))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/orders", status_code=201)
def create_order(
    order: OrderRequest, product_ids: Annotated[set[int], Depends(get_product_ids)]
) -> Order:
    if order.product_id not in product_ids:
        raise HTTPException(status_code=404, detail="unknown product")
    reserve_stock()
    return Order(id=next(order_ids), **order.model_dump())
