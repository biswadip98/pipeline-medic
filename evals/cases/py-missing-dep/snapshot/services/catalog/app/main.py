from fastapi import FastAPI
from pydantic import BaseModel
from slugify import slugify


class Product(BaseModel):
    id: int
    name: str
    price_cents: int


PRODUCTS = [
    Product(id=1, name="Coffee mug", price_cents=1200),
    Product(id=2, name="Notebook", price_cents=650),
    Product(id=3, name="Sticker pack", price_cents=400),
]

app = FastAPI(title="catalog")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/products")
def list_products() -> list[Product]:
    return PRODUCTS


@app.get("/products/by-slug/{slug}")
def products_by_slug(slug: str) -> list[Product]:
    return [product for product in PRODUCTS if slugify(product.name) == slug]
