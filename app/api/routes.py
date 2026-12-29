from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select

from app.api.dependencies import AdminIdentity, CurrentIdentity, CustomerIdentity, Database
from app.models import Product
from app.schemas.identity import (DemoLoginRequest, ErrorResponse, LoginRequest, LoginResponse, LogoutResponse,
                                  ProductListResponse, UserResponse, ValidationErrorResponse)
from app.services import identity
from app.schemas.quote import QuoteRequest, QuoteResponse
from app.services.pricing import quote_products
from app.api.order_inputs import (no_cancel_payload, no_payment_payload, no_reconciliation_payload,
                                  no_refund_payload, order_identifier, pagination, request_key)
from app.schemas.orders import CreateOrderRequest, OrderListResponse, OrderResponse
from app.schemas.payments import PaymentResponse
from app.schemas.refunds import RefundResponse
from app.schemas.reconciliation import ReconciliationResponse
from app.services import orders as order_service
from app.services import reconciliation as reconciliation_service

router = APIRouter(prefix="/api/v1", responses={
    401: {"model": ErrorResponse, "description": "Missing, invalid or expired credentials"},
    403: {"model": ErrorResponse, "description": "Insufficient role permissions"},
    422: {"model": ValidationErrorResponse, "description": "Invalid request; input values are omitted"},
    503: {"model": ErrorResponse, "description": "Database not initialized, or busy/state retries exhausted"},
})


@router.post("/auth/login", response_model=LoginResponse, tags=["auth"])
def login(body: LoginRequest, db: Database):
    """Log in with a seeded demo account; token lifetime is 24 hours."""
    token, user = identity.login(db, body.username, body.password)
    return LoginResponse(access_token=token, expires_in=identity.TOKEN_LIFETIME_SECONDS,
                         user=UserResponse.model_validate(user))


@router.post("/auth/demo-login", response_model=LoginResponse, include_in_schema=False)
def demo_login(body: DemoLoginRequest, db: Database, request: Request):
    """Localhost-only demo quick-login (short 15-min TTL, disabled in production/off-switch)."""
    client_host = request.client.host if request.client else None
    token, user = identity.demo_login(db, body.account, client_host=client_host)
    return LoginResponse(access_token=token, expires_in=identity.DEMO_TOKEN_LIFETIME_SECONDS,
                         user=UserResponse.model_validate(user))


@router.get("/auth/me", response_model=UserResponse, tags=["auth"])
def me(current: CurrentIdentity):
    return current.user


@router.post("/auth/logout", response_model=LogoutResponse, tags=["auth"])
def logout(current: CurrentIdentity, db: Database):
    """Revoke only the supplied session, leaving other logins active."""
    identity.logout(db, current)
    return LogoutResponse()


@router.get("/products", response_model=ProductListResponse, tags=["products"])
def products(db: Database):
    """Public catalog: active products, including those with zero stock."""
    return {"items": db.scalars(select(Product).where(Product.active.is_(True)).order_by(Product.id)).all()}


@router.get("/admin/products", response_model=ProductListResponse, tags=["admin"])
def admin_products(current: AdminIdentity, db: Database):
    """Administrator catalog includes inactive products. Read only."""
    return {"items": db.scalars(select(Product).order_by(Product.id)).all()}


@router.post("/orders/quote", response_model=QuoteResponse, tags=["orders"], responses={
    404: {"model": ErrorResponse, "description": "Product not found"},
    409: {"model": ErrorResponse, "description": "Inactive product or insufficient stock"},
    422: {"model": ValidationErrorResponse | ErrorResponse,
          "description": "Invalid input or subtotal outside 1..1000000 cents"},
})
def quote(body: QuoteRequest, current: CustomerIdentity, db: Database):
    """Quote current server prices in integer cents; does not create an order or reserve stock."""
    return quote_products(db, body.items)


@router.post("/orders", response_model=OrderResponse, status_code=201, tags=["orders"], responses={
    200: {"model": OrderResponse, "description": "Existing order for the same user, key and normalized request"},
    404: {"model": ErrorResponse, "description": "Product not found"},
    409: {"model": ErrorResponse, "description": "Key conflict, inactive product or insufficient stock"},
    422: {"model": ValidationErrorResponse | ErrorResponse, "description": "Invalid input or subtotal out of range"},
})
def create_order(body: CreateOrderRequest, current: CustomerIdentity, db: Database,
                 key: Annotated[str, Depends(request_key)], request: Request, response: Response):
    """Reprice and atomically save stock, snapshots and audit; replay a successful key without another deduction."""
    result, created = order_service.create_order(db, current, body.items, key, request.state.request_id)
    response.status_code = 201 if created else 200
    request.state.order_id = result.id
    return result


@router.get("/orders", response_model=OrderListResponse, tags=["orders"])
def orders(current: CustomerIdentity, db: Database, paging: Annotated[tuple[int, int], Depends(pagination)]):
    """Current customer's orders, newest first. Canonical positive decimal pagination only."""
    return order_service.list_orders(db, current.user.id, *paging)


@router.get("/orders/{order_id}", response_model=OrderResponse, tags=["orders"], responses={
    404: {"model": ErrorResponse, "description": "Order missing or owned by a different customer"},
})
def order_detail(current: CustomerIdentity, db: Database,
                 selected_id: Annotated[int, Depends(order_identifier)], request: Request):
    result = order_service.get_order(db, selected_id, current.user.id)
    request.state.order_id = result.id
    return result


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse, tags=["orders"], responses={
    404: {"model": ErrorResponse, "description": "Order missing or owned by a different customer"},
    409: {"model": ErrorResponse, "description": "Order is neither pending nor already cancelled"},
    500: {"model": ErrorResponse, "description": "Unexpected failure; uncommitted changes are rolled back"},
})
def cancel_order(current: CustomerIdentity, db: Database,
                 selected_id: Annotated[int, Depends(order_identifier)],
                 no_payload: Annotated[None, Depends(no_cancel_payload)], request: Request):
    """No body/query required or accepted. Cancel once, release stock once; repeat returns the cancelled order."""
    result = order_service.cancel_order(db, current, selected_id, request.state.request_id)
    request.state.order_id = result.id
    return result


@router.post("/orders/{order_id}/pay", response_model=PaymentResponse, tags=["orders"], responses={
    404: {"model": ErrorResponse, "description": "Order missing or owned by a different customer"},
    409: {"model": ErrorResponse, "description": "Cancelled or refunded orders cannot be paid"},
    500: {"model": ErrorResponse, "description": "Unexpected failure or inconsistent stored payment; changes rolled back"},
})
def pay_order(current: CustomerIdentity, db: Database,
              selected_id: Annotated[int, Depends(order_identifier)],
              no_payload: Annotated[None, Depends(no_payment_payload)], request: Request):
    """Local simulation only: no real charge. No body/query accepted; repeated payment returns the original receipt."""
    result = order_service.pay_order(db, current, selected_id, request.state.request_id)
    request.state.order_id = result.order_id
    return result


@router.post("/orders/{order_id}/refund", response_model=RefundResponse, tags=["orders"], responses={
    404: {"model": ErrorResponse, "description": "Order missing or owned by a different customer"},
    409: {"model": ErrorResponse, "description": "Pending or cancelled orders cannot be refunded"},
    500: {"model": ErrorResponse, "description": "Unexpected failure or inconsistent stored data; changes rolled back"},
})
def refund_order(current: CustomerIdentity, db: Database,
                 selected_id: Annotated[int, Depends(order_identifier)],
                 no_payload: Annotated[None, Depends(no_refund_payload)], request: Request):
    """Local full refund including shipping. No body/query; repeat returns the original refund without more stock."""
    result = order_service.refund_order(db, current, selected_id, request.state.request_id)
    request.state.order_id = result.order_id
    return result


@router.get("/admin/orders", response_model=OrderListResponse, tags=["admin"])
def all_orders(current: AdminIdentity, db: Database, paging: Annotated[tuple[int, int], Depends(pagination)]):
    """Administrator read-only view of all orders; no customer operations allowed."""
    return order_service.list_orders(db, None, *paging)


@router.get("/admin/reconciliation", response_model=ReconciliationResponse, tags=["admin"])
def reconciliation(current: AdminIdentity, db: Database,
                   no_payload: Annotated[None, Depends(no_reconciliation_payload)]):
    """Administrator ledger reconciliation. Reports inconsistencies; never repairs them."""
    return reconciliation_service.reconcile(db)
