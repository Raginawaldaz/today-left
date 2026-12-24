"""请求与响应数据模型。"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Priority = Literal["high", "medium", "low"]
TaskStatus = Literal["todo", "done"]


def _strip_required(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{field}不能为空")
    return text


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def name_ok(cls, value: str) -> str:
        return _strip_required(value, "项目名称")

    @field_validator("summary")
    @classmethod
    def summary_ok(cls, value: str) -> str:
        return value.strip()


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    summary: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None

    @field_validator("name")
    @classmethod
    def name_ok(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "项目名称")

    @field_validator("summary")
    @classmethod
    def summary_ok(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()


class ProjectOut(BaseModel):
    id: int
    name: str
    summary: str
    archived: bool
    created_at: str
    open_count: int = 0


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=4000)
    project_id: int | None = None
    priority: Priority = "medium"
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def title_ok(cls, value: str) -> str:
        return _strip_required(value, "任务标题")

    @field_validator("detail")
    @classmethod
    def detail_ok(cls, value: str) -> str:
        return value.strip()


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    detail: str | None = Field(default=None, max_length=4000)
    project_id: int | None = None
    clear_project: bool = False
    priority: Priority | None = None
    due_date: date | None = None
    clear_due_date: bool = False
    status: TaskStatus | None = None

    @field_validator("title")
    @classmethod
    def title_ok(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "任务标题")

    @field_validator("detail")
    @classmethod
    def detail_ok(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()


class TaskOut(BaseModel):
    id: int
    project_id: int | None
    project_name: str | None = None
    title: str
    detail: str
    priority: Priority
    due_date: date | None
    status: TaskStatus
    created_at: str
    completed_at: str | None


class TodayOut(BaseModel):
    today: date
    remaining: int
    done_today_count: int
    overdue: list[TaskOut]
    due_today: list[TaskOut]
    in_progress: list[TaskOut]
    later: list[TaskOut]
    done_today: list[TaskOut]


class SettingsUpdate(BaseModel):
    llm_base_url: str = Field(default="", max_length=300)
    llm_api_key: str | None = Field(default=None, max_length=300)
    llm_model: str = Field(default="", max_length=120)
    llm_supports_vision: bool = False

    @field_validator("llm_base_url", "llm_model")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("llm_api_key")
    @classmethod
    def strip_key(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()


class SettingsOut(BaseModel):
    llm_base_url: str
    llm_model: str
    llm_supports_vision: bool
    llm_key_set: bool
    llm_configured: bool


class ExtractTask(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=4000)
    priority: Priority = "medium"
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def title_ok(cls, value: str) -> str:
        return _strip_required(value, "任务标题")

    @field_validator("detail")
    @classmethod
    def detail_ok(cls, value: str) -> str:
        return value.strip()

    @field_validator("priority", mode="before")
    @classmethod
    def priority_ok(cls, value: str | None) -> str:
        text = str(value or "medium").strip().lower()
        return text if text in {"high", "medium", "low"} else "medium"

    @field_validator("due_date", mode="before")
    @classmethod
    def due_ok(cls, value):
        if value in ("", None):
            return None
        return value


class ExtractProject(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=2000)
    existing_id: int | None = None
    tasks: list[ExtractTask] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def name_ok(cls, value: str) -> str:
        return _strip_required(value, "项目名称")

    @field_validator("summary")
    @classmethod
    def summary_ok(cls, value: str) -> str:
        return value.strip()


class ExtractDraft(BaseModel):
    projects: list[ExtractProject]


class ExtractRequest(BaseModel):
    text: str = Field(default="", max_length=20000)

    @field_validator("text")
    @classmethod
    def text_ok(cls, value: str) -> str:
        return value.strip()


class ImportRequest(BaseModel):
    projects: list[ExtractProject]


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    password_confirm: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def username_ok(cls, value: str) -> str:
        return _strip_required(value, "用户名")

    @field_validator("password", "password_confirm")
    @classmethod
    def password_ok(cls, value: str) -> str:
        if len(value) < 8 or len(value) > 128:
            raise ValueError("密码长度须为 8 到 128 个字符")
        return value


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def username_ok(cls, value: str) -> str:
        return _strip_required(value, "用户名")


class AuthStatusOut(BaseModel):
    logged_in: bool
    username: str | None = None
    has_accounts: bool
