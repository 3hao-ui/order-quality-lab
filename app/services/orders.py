"""Order creation, cancellation, simulated payment and full refund transactions."""
import hashlib
import json
import time

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.db.errors import is_db_busy
from app.models import AuditEvent, AuthSession, Order, OrderItem, Payment, Product, Refund, User
from app.schemas.orders import OrderListResponse, OrderResponse
from app.schemas.payments import PaymentResponse
from app.schemas.refunds import RefundResponse
from app.schemas.quote import QuoteItemRequest, QuotedItem
from app.services.identity import Identity, require_role, unauthorized
from app.services.pricing import quote_products


def request_digest(items: list[QuoteItemRequest]) -> str:
    canonical = {"items": [{"product_id": item.product_id, "quantity": item.quantity}
                           for item in sorted(items, key=lambda item: item.product_id)]}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def _response(order: Order, lines: list[OrderItem]) -> OrderResponse:
    return OrderResponse(
        id=order.id, user_id=order.user_id, status=order.status, created_at=order.created_at,
        items=[QuotedItem(product_id=line.product_id, name=line.name_snapshot,
                          unit_price_cents=line.unit_price_cents, quantity=line.quantity,
                          line_total_cents=line.unit_price_cents * line.quantity) for line in lines],
        subtotal_cents=order.subtotal_cents, discount_cents=order.discount_cents,
        shipping_cents=order.shipping_cents, total_cents=order.total_cents,
    )


def order_response(db: Session, order: Order) -> OrderResponse:
    lines = list(db.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.product_id)))
    return _response(order, lines)


def _replay(db: Session, order: Order, digest: str) -> OrderResponse:
    if order.request_hash != digest:
        raise HTTPException(status_code=409, detail="Idempotency key was used for a different request")
    return order_response(db, order)


def _check_customer(db: Session, user_id: int, session_id: int) -> None:
    # The dependency authenticated once. Recheck after every transaction restart.
    user = db.scalar(select(User).join(AuthSession, AuthSession.user_id == User.id).where(
        User.id == user_id, User.active.is_(True), AuthSession.id == session_id,
        AuthSession.revoked_at.is_(None), AuthSession.expires_at > int(time.time()),
    ))
    if user is None:
        raise unauthorized()
    require_role(Identity(user=user, session_id=session_id), "customer")


def create_order(db: Session, current: Identity, items: list[QuoteItemRequest],
                 key: str, request_id: str) -> tuple[OrderResponse, bool]:
    user_id, session_id = current.user.id, current.session_id
    digest = request_digest(items)
    existing_statement = select(Order).where(Order.user_id == user_id, Order.request_key == key)
    # Authentication opened a read transaction. Start a fresh unit of work, and
    # never retry while retaining a stale read snapshot or a partial stock update.
    db.rollback()
    for attempt in range(3):
        try:
            _check_customer(db, user_id, session_id)
            existing = db.scalar(existing_statement)
            if existing is not None:
                result = _replay(db, existing, digest)
                db.rollback()
                return result, False

            quoted = quote_products(db, items)
            now = int(time.time())
            order = Order(user_id=user_id, status="pending", request_key=key, request_hash=digest,
                          created_at=now, subtotal_cents=quoted.subtotal_cents,
                          discount_cents=quoted.discount_cents, shipping_cents=quoted.shipping_cents,
                          total_cents=quoted.total_cents)
            db.add(order)
            db.flush()
            for line in quoted.items:
                changed = db.execute(update(Product).where(
                    Product.id == line.product_id, Product.active.is_(True), Product.stock >= line.quantity,
                    Product.price_cents == line.unit_price_cents, Product.name == line.name,
                ).values(stock=Product.stock - line.quantity).execution_options(synchronize_session=False))
                if changed.rowcount != 1:
                    raise HTTPException(status_code=409, detail="Product changed or stock is insufficient; retry with a fresh quote")
                db.add(OrderItem(order_id=order.id, product_id=line.product_id, name_snapshot=line.name,
                                 unit_price_cents=line.unit_price_cents, quantity=line.quantity))
            db.flush()
            db.add(AuditEvent(actor_id=user_id, order_id=order.id, event_type="order_created",
                              request_id=request_id, created_at=now))
            db.flush()
            result = order_response(db, order)
            db.commit()  # A successful HTTP result is only returned after commit.
            return result, True
        except OperationalError as error:
            db.rollback()
            if not is_db_busy(error):
                raise
            if attempt == 2:
                raise HTTPException(status_code=503, detail="Database is busy; retry with the same idempotency key",
                                    headers={"Retry-After": "1"}) from None
            time.sleep(0.025 * (attempt + 1))
        except IntegrityError:
            db.rollback()
            # A competing successful request may have won the unique key. Other
            # integrity failures must remain failures; never fabricate success.
            _check_customer(db, user_id, session_id)
            existing = db.scalar(existing_statement)
            if existing is not None:
                result = _replay(db, existing, digest)
                db.rollback()
                return result, False
            db.rollback()
            raise
        except BaseException:
            db.rollback()
            raise
    raise AssertionError("Unreachable retry state")


def _stock_return_lines(db: Session, order_id: int) -> list[OrderItem]:
    """Read historical quantities and reject invalid stored stock before writing."""
    lines = list(db.scalars(select(OrderItem).where(OrderItem.order_id == order_id)
                           .order_by(OrderItem.product_id)))
    if not 1 <= len(lines) <= 20 or any(type(line.quantity) is not int or
                                        not 1 <= line.quantity <= 99 for line in lines):
        raise ValueError("Invalid stored order quantities")
    products = {product.id: product for product in db.scalars(
        select(Product).where(Product.id.in_([line.product_id for line in lines])))}
    if any(line.product_id not in products or type(products[line.product_id].stock) is not int or
           products[line.product_id].stock < 0 for line in lines):
        raise ValueError("Invalid stored stock")
    return lines


def _return_stock(db: Session, lines: list[OrderItem]) -> None:
    for line in lines:
        # Add to current stock, ignoring current name/price/active. The bound
        # prevents SQLite integer overflow from silently becoming a REAL value.
        restored = db.execute(update(Product).where(
            Product.id == line.product_id, Product.stock >= 0,
            Product.stock <= 9_223_372_036_854_775_807 - line.quantity,
        ).values(stock=Product.stock + line.quantity).execution_options(synchronize_session=False))
        if restored.rowcount != 1:
            raise ValueError("Cannot restore stored order quantity")


def cancel_order(db: Session, current: Identity, order_id: int, request_id: str) -> OrderResponse:
    user_id, session_id = current.user.id, current.session_id
    db.rollback()
    for attempt in range(3):
        try:
            _check_customer(db, user_id, session_id)
            order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            if order.status == "cancelled":
                result = order_response(db, order)
                db.rollback()
                return result
            if order.status != "pending":
                raise HTTPException(status_code=409, detail="Only pending orders can be cancelled")

            lines = _stock_return_lines(db, order.id)

            changed = db.execute(update(Order).where(
                Order.id == order_id, Order.user_id == user_id, Order.status == "pending",
            ).values(status="cancelled").execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                # A competing state change requires a fresh transaction before
                # deciding whether this is a replay or a forbidden transition.
                db.rollback()
                if attempt == 2:
                    raise HTTPException(status_code=503, detail="Order changed; retry cancellation",
                                        headers={"Retry-After": "1"})
                continue
            _return_stock(db, lines)
            db.add(AuditEvent(actor_id=user_id, order_id=order.id, event_type="order_cancelled",
                              request_id=request_id, created_at=int(time.time())))
            db.flush()
            db.refresh(order)  # The conditional UPDATE bypassed the ORM cache.
            result = _response(order, lines)
            db.commit()
            return result
        except OperationalError as error:
            db.rollback()
            if not is_db_busy(error):
                raise
            if attempt == 2:
                raise HTTPException(status_code=503, detail="Database is busy; retry cancellation",
                                    headers={"Retry-After": "1"}) from None
            time.sleep(0.025 * (attempt + 1))
        except BaseException:
            db.rollback()
            raise
    raise AssertionError("Unreachable retry state")


def _payment_response(order: Order, payment: Payment | None) -> PaymentResponse:
    # SQLite's older order table permits REAL values. Never coerce a corrupted
    # amount into integer cents, or fabricate a receipt for a missing payment.
    if (type(order.total_cents) is not int or order.total_cents <= 0 or payment is None or
            type(payment.amount_cents) is not int or payment.amount_cents != order.total_cents or
            type(payment.created_at) is not int or payment.created_at <= 0):
        raise ValueError("Invalid stored payment or order amount")
    return PaymentResponse(id=payment.id, order_id=payment.order_id,
                           amount_cents=payment.amount_cents, created_at=payment.created_at)


def pay_order(db: Session, current: Identity, order_id: int, request_id: str) -> PaymentResponse:
    """Record a simulated payment once. The order already reserved its stock."""
    user_id, session_id = current.user.id, current.session_id
    db.rollback()
    for attempt in range(3):
        try:
            _check_customer(db, user_id, session_id)
            order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            if order.status == "paid":
                payment = db.scalar(select(Payment).where(Payment.order_id == order_id))
                result = _payment_response(order, payment)
                db.rollback()
                return result
            if order.status != "pending":
                raise HTTPException(status_code=409, detail="Only pending orders can be paid")
            if type(order.total_cents) is not int or order.total_cents <= 0:
                raise ValueError("Invalid stored order amount")

            changed = db.execute(update(Order).where(
                Order.id == order_id, Order.user_id == user_id, Order.status == "pending",
            ).values(status="paid").execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                # Cancel/pay may have won. Re-read only after ending this snapshot.
                db.rollback()
                if attempt == 2:
                    raise HTTPException(status_code=503, detail="Order changed; retry payment",
                                        headers={"Retry-After": "1"})
                continue
            now = int(time.time())
            payment = Payment(order_id=order_id, amount_cents=order.total_cents, created_at=now)
            db.add(payment)
            db.flush()
            db.add(AuditEvent(actor_id=user_id, order_id=order_id, event_type="order_paid",
                              request_id=request_id, created_at=now))
            db.flush()
            result = _payment_response(order, payment)
            db.commit()
            return result
        except OperationalError as error:
            db.rollback()
            if not is_db_busy(error):
                raise
            if attempt == 2:
                raise HTTPException(status_code=503, detail="Database is busy; retry payment",
                                    headers={"Retry-After": "1"}) from None
            time.sleep(0.025 * (attempt + 1))
        except BaseException:
            # A unique constraint is the final guard, not proof that this request
            # succeeded. Unrelated integrity failures must stay errors.
            db.rollback()
            raise
    raise AssertionError("Unreachable retry state")


def _refund_response(order: Order, refund: Refund | None) -> RefundResponse:
    if (type(order.total_cents) is not int or order.total_cents <= 0 or refund is None or
            type(refund.amount_cents) is not int or refund.amount_cents != order.total_cents or
            type(refund.created_at) is not int or refund.created_at <= 0):
        raise ValueError("Invalid stored refund or order amount")
    return RefundResponse(id=refund.id, order_id=refund.order_id,
                          amount_cents=refund.amount_cents, created_at=refund.created_at)


def refund_order(db: Session, current: Identity, order_id: int, request_id: str) -> RefundResponse:
    """Refund the original paid amount and return historical stock exactly once."""
    user_id, session_id = current.user.id, current.session_id
    db.rollback()
    for attempt in range(3):
        try:
            _check_customer(db, user_id, session_id)
            order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            if order.status not in {"paid", "refunded"}:
                raise HTTPException(status_code=409, detail="Only paid orders can be refunded")
            payment = db.scalar(select(Payment).where(Payment.order_id == order_id))
            _payment_response(order, payment)  # Validate the money before any refund or replay.
            if order.status == "refunded":
                refund = db.scalar(select(Refund).where(Refund.order_id == order_id))
                result = _refund_response(order, refund)
                db.rollback()
                return result

            lines = _stock_return_lines(db, order_id)
            changed = db.execute(update(Order).where(
                Order.id == order_id, Order.user_id == user_id, Order.status == "paid",
            ).values(status="refunded").execution_options(synchronize_session=False))
            if changed.rowcount != 1:
                db.rollback()
                if attempt == 2:
                    raise HTTPException(status_code=503, detail="Order changed; retry refund",
                                        headers={"Retry-After": "1"})
                continue
            _return_stock(db, lines)
            now = int(time.time())
            refund = Refund(order_id=order_id, amount_cents=order.total_cents, created_at=now)
            db.add(refund)
            db.flush()
            db.add(AuditEvent(actor_id=user_id, order_id=order_id, event_type="order_refunded",
                              request_id=request_id, created_at=now))
            db.flush()
            result = _refund_response(order, refund)
            db.commit()
            return result
        except OperationalError as error:
            db.rollback()
            if not is_db_busy(error):
                raise
            if attempt == 2:
                raise HTTPException(status_code=503, detail="Database is busy; retry refund",
                                    headers={"Retry-After": "1"}) from None
            time.sleep(0.025 * (attempt + 1))
        except BaseException:
            # Includes unique/FK/CHECK failures: never turn corruption into a receipt.
            db.rollback()
            raise
    raise AssertionError("Unreachable retry state")


def get_order(db: Session, order_id: int, user_id: int) -> OrderResponse:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order_response(db, order)


def list_orders(db: Session, user_id: int | None, page: int, page_size: int) -> OrderListResponse:
    filters = (Order.user_id == user_id,) if user_id is not None else ()
    total = db.scalar(select(func.count()).select_from(Order).where(*filters))
    orders = list(db.scalars(select(Order).where(*filters).order_by(Order.id.desc())
                            .offset((page - 1) * page_size).limit(page_size)))
    grouped = {order.id: [] for order in orders}
    if orders:
        for line in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(grouped)).order_by(OrderItem.product_id)):
            grouped[line.order_id].append(line)
    return OrderListResponse(items=[_response(order, grouped[order.id]) for order in orders],
                             total=total, page=page, page_size=page_size)
