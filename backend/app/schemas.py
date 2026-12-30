from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, field_validator, model_validator

from .models import CN


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Request):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,40}$")
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    is_admin: bool


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class NoticeCreate(Request):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    category: Literal["竞赛", "讲座", "活动", "考试", "其他"]
    department: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=100000)
    requirements: str = Field(min_length=1, max_length=5000)
    method: str = Field(min_length=1, max_length=5000)
    deadline: datetime
    materials: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=100)
    team_min: int | None = Field(None, ge=1, le=1000)
    team_max: int | None = Field(None, ge=1, le=1000)
    source_url: str | None = Field(None, max_length=2048)

    @field_validator("source_url")
    @classmethod
    def validate_link(cls, value):
        if value is not None:
            TypeAdapter(HttpUrl).validate_python(value)
        return value

    @field_validator("deadline")
    @classmethod
    def to_beijing(cls, value):
        return value.astimezone(CN).replace(tzinfo=None) if value.tzinfo else value

    @model_validator(mode="after")
    def validate_team(self):
        if (self.team_min is None) != (self.team_max is None):
            raise ValueError("请同时提供组队人数上下限")
        if self.team_min and self.team_min > self.team_max:
            raise ValueError("最少人数不能超过最多人数")
        return self


class NoticeOut(NoticeCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    is_demo: bool
    created_at: datetime


class TaskCreate(Request):
    notice_id: int = Field(gt=0)


class TaskUpdate(Request):
    version: int = Field(ge=1)
    done: bool | None = None
    checked: list[Annotated[int, Field(strict=True, ge=0)]] | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def validate_update(self):
        if self.done is None and self.checked is None:
            raise ValueError("请提交完成状态或清单勾选项")
        return self


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    notice_id: int
    notice: NoticeOut
    done: bool
    checked: list[int]
    version: int
