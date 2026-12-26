"""Public local-demo fixtures. Existing rows are deliberately never reset."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import Product, User

DEMO_USERS = (
    ("student_a", "Study-A-2027!", "customer"),
    ("student_b", "Study-B-2027!", "customer"),
    ("admin", "Study-Admin-2027!", "admin"),
)
DEMO_PRODUCTS = (
    (1, "标准键盘", 9900, 20, True),
    (2, "无线鼠标", 4900, 30, True),
    (3, "便携硬盘", 20000, 10, True),
    (4, "缺货演示商品", 100, 0, True),
    (5, "下架演示商品", 1999, 5, False),
    (6, "边界测试配件", 1, 1000, True),
)


def seed_demo(session: Session) -> dict[str, int]:
    created = {"users_created": 0, "products_created": 0}
    for username, password, role in DEMO_USERS:
        if session.scalar(select(User.id).where(User.username == username)) is None:
            session.add(User(username=username, password_hash=hash_password(password), role=role))
            created["users_created"] += 1
    for product_id, name, price, stock, active in DEMO_PRODUCTS:
        if session.get(Product, product_id) is None:
            session.add(Product(id=product_id, name=name, price_cents=price, stock=stock, active=active))
            created["products_created"] += 1
    session.flush()
    return created
