from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class DemoLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: Literal["student_a", "student_b", "admin"]


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: Literal["customer", "admin"]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserResponse


class LogoutResponse(BaseModel):
    message: str = "Logged out"


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    price_cents: int
    stock: int
    active: bool


class ProductListResponse(BaseModel):
    items: list[ProductResponse]


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str


class ValidationField(BaseModel):
    loc: list[str | int]
    type: str
    message: str


class ValidationErrorResponse(ErrorResponse):
    fields: list[ValidationField]
