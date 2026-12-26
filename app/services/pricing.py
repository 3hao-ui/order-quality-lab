"""Read-only quotes. Order creation must re-read prices and check stock again."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product
from app.schemas.quote import QuoteItemRequest, QuoteResponse, QuotedItem


def quote_products(db: Session, items: list[QuoteItemRequest]) -> QuoteResponse:
    products = {product.id: product for product in db.scalars(
        select(Product).where(Product.id.in_([item.product_id for item in items]))
    )}
    lines = []
    # Stable ordering makes the returned calculation easier to compare in tests.
    for item in sorted(items, key=lambda entry: entry.product_id):
        product = products.get(item.product_id)
        if product is None:
            raise HTTPException(status_code=404, detail=f"Product {item.product_id} not found")
        if not product.active:
            raise HTTPException(status_code=409, detail=f"Product {item.product_id} is inactive")
        # SQLite has loose type affinity; never silently round corrupt money data.
        if type(product.price_cents) is not int or product.price_cents <= 0:
            raise ValueError("Invalid stored product price")
        if type(product.stock) is not int or product.stock < 0:
            raise ValueError("Invalid stored product stock")
        if product.stock < item.quantity:
            raise HTTPException(status_code=409, detail=f"Insufficient stock for product {item.product_id}")
        lines.append(QuotedItem(
            product_id=product.id, name=product.name, unit_price_cents=product.price_cents,
            quantity=item.quantity, line_total_cents=product.price_cents * item.quantity,
        ))
    subtotal = sum(line.line_total_cents for line in lines)
    if not 1 <= subtotal <= 1_000_000:
        raise HTTPException(status_code=422, detail="Subtotal must be between 1 and 1000000 cents")
    discount = 2000 if subtotal >= 20000 else 0
    discounted = subtotal - discount
    shipping = 0 if discounted >= 9900 else 1000
    # No inserts, updates or commits: a quote does not reserve stock or create an order.
    return QuoteResponse(items=lines, subtotal_cents=subtotal, discount_cents=discount,
                         shipping_cents=shipping, total_cents=discounted + shipping)
