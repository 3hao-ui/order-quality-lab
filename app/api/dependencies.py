from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.services.identity import Identity, authenticate, require_role, unauthorized

bearer = HTTPBearer(auto_error=False, scheme_name="BearerToken")


def get_db(request: Request):
    database_path = getattr(request.app.state, "database_path", None)
    if database_path is not None and not database_path.is_file():
        raise HTTPException(status_code=503, detail="Initialize the database with: python -m app.db init")
    # No shared global Session; closing also rolls back any unfinished transaction.
    with request.app.state.session_factory() as session:
        yield session


Database = Annotated[Session, Depends(get_db)]


def get_identity(db: Database,
                 request: Request,
                 credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Identity:
    # Support proxy-safe X-OrderLab-Token when a cloud gateway (e.g. ModelScope Studios)
    # strips or overwrites the standard Authorization header.
    proxy_token = request.headers.get("X-OrderLab-Token")
    if proxy_token is not None:
        return authenticate(db, proxy_token.strip())
    if credentials is None:
        raise unauthorized()
    return authenticate(db, credentials.credentials)


CurrentIdentity = Annotated[Identity, Depends(get_identity)]


def get_admin(identity: CurrentIdentity) -> Identity:
    return require_role(identity, "admin")


def get_customer(identity: CurrentIdentity) -> Identity:
    return require_role(identity, "customer")


AdminIdentity = Annotated[Identity, Depends(get_admin)]
CustomerIdentity = Annotated[Identity, Depends(get_customer)]
