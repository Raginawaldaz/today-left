"""请求与响应数据模型。"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Priority = Literal["high", "medium", "low"]
TaskStatus = Literal["todo", "done"]


def _strip_required(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{field}不能为空")
    return text


GIT_REPO_PATH_MAX = 1000
GIT_AUTHOR_FIELD_MAX = 2000
DUE_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def normalize_due_time(value: object) -> str | None:
    """把截止时间规范成 HH:MM；空值返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) >= 8 and text[2] == ":" and text[5] == ":":
        text = text[:5]
    if not DUE_TIME_PATTERN.match(text):
        raise ValueError("截止时间须为 HH:MM")
    return text


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=2000)
    git_repo_path: str = Field(default="", max_length=GIT_REPO_PATH_MAX)

    @field_validator("name")
    @classmethod
    def name_ok(cls, value: str) -> str:
        return _strip_required(value, "项目名称")

    @field_validator("summary")
    @classmethod
    def summary_ok(cls, value: str) -> str:
        return value.strip()

    @field_validator("git_repo_path")
    @classmethod
    def git_repo_path_ok(cls, value: str) -> str:
        return value.strip()


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    summary: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None
    git_repo_path: str | None = Field(default=None, max_length=GIT_REPO_PATH_MAX)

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

    @field_validator("git_repo_path")
    @classmethod
    def git_repo_path_ok(cls, value: str | None) -> str | None:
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
    git_repo_path: str = ""


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default="", max_length=4000)
    project_id: int | None = None
    priority: Priority = "medium"
    due_date: date | None = None
    due_time: str | None = None

    @field_validator("title")
    @classmethod
    def title_ok(cls, value: str) -> str:
        return _strip_required(value, "任务标题")

    @field_validator("detail")
    @classmethod
    def detail_ok(cls, value: str) -> str:
        return value.strip()

    @field_validator("due_time", mode="before")
    @classmethod
    def due_time_ok(cls, value: object) -> str | None:
        return normalize_due_time(value)

    @model_validator(mode="after")
    def due_time_needs_date(self) -> TaskCreate:
        if self.due_time and self.due_date is None:
            raise ValueError("截止时间需要先填写截止日期")
        return self


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    detail: str | None = Field(default=None, max_length=4000)
    project_id: int | None = None
    clear_project: bool = False
    priority: Priority | None = None
    due_date: date | None = None
    due_time: str | None = None
    clear_due_date: bool = False
    clear_due_time: bool = False
    status: TaskStatus | None = None

    @field_validator("due_time", mode="before")
    @classmethod
    def due_time_ok(cls, value: object) -> str | None:
        return normalize_due_time(value)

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
    due_time: str | None = None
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
    git_author_names: str | None = Field(default=None, max_length=GIT_AUTHOR_FIELD_MAX)
    git_author_emails: str | None = Field(default=None, max_length=GIT_AUTHOR_FIELD_MAX)
    ai_source: Literal["api", "agent"] | None = None
    ai_agent_id: str | None = Field(default=None, max_length=40)
    ai_agent_model: str | None = Field(default=None, max_length=120)
    ai_agent_effort: str | None = Field(default=None, max_length=40)

    @field_validator("ai_agent_id", "ai_agent_model", "ai_agent_effort")
    @classmethod
    def strip_ai_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()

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

    @field_validator("git_author_names", "git_author_emails")
    @classmethod
    def strip_git_authors(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return value.strip()


class SettingsOut(BaseModel):
    llm_base_url: str
    llm_model: str
    llm_supports_vision: bool
    llm_key_set: bool
    llm_configured: bool
    git_author_names: str = ""
    git_author_emails: str = ""
    ai_source: str = "api"
    ai_agent_id: str = ""
    ai_agent_model: str = ""
    ai_agent_effort: str = ""
    ai_ready: bool = False
    ai_supports_vision: bool = False
    ai_label: str = ""
    ai_note: str = ""


class AiAgentsOut(BaseModel):
    agents: list[dict]
    default_agent_id: str = ""


class AiAgentOptionsOut(BaseModel):
    models: list[dict]
    efforts: list[dict]


class AiCancelOut(BaseModel):
    cancelled: int


class DesktopPrefsOut(BaseModel):
    pet_enabled: bool
    pet_size: int


class DesktopPrefsUpdate(BaseModel):
    pet_enabled: bool | None = None
    pet_size: int | None = Field(default=None, ge=56, le=132)

    @model_validator(mode="after")
    def at_least_one_pref(self) -> DesktopPrefsUpdate:
        if self.pet_enabled is None and self.pet_size is None:
            raise ValueError("至少提供一项桌宠偏好")
        return self


PetImageState = Literal["idle", "happy", "urgent", "draft"]


class PetProfileImagesOut(BaseModel):
    idle: str | None = None
    happy: str | None = None
    urgent: str | None = None
    draft: str | None = None


class PetProfileOut(BaseModel):
    name: str
    customized: bool
    images: PetProfileImagesOut


class PetProfileNameUpdate(BaseModel):
    name: str = ""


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
    remember: bool = False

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
    remember: bool = False

    @field_validator("username")
    @classmethod
    def username_ok(cls, value: str) -> str:
        return _strip_required(value, "用户名")


class AuthStatusOut(BaseModel):
    logged_in: bool
    username: str | None = None
    has_accounts: bool


class RememberedLoginOut(BaseModel):
    remembered: bool
    username: str | None = None
    password: str | None = None


WEEKLY_REPORT_PROMPT_MAX = 8000
WEEKLY_REPORT_DATES_MAX = 366
WEEKLY_REPORT_TASK_IDS_MAX = 500
WEEKLY_REPORT_GIT_HASHES_MAX = 500
WEEKLY_REPORT_FILES_MAX = 500
WeeklyReportMode = Literal["ai", "plain"]


class WeeklyReportDateCount(BaseModel):
    date: str
    count: int
    git_count: int = 0
    file_count: int = 0


class WeeklyReportDatesOut(BaseModel):
    dates: list[WeeklyReportDateCount]
    weekly_report_prompt: str


class WeeklyReportTasksRequest(BaseModel):
    dates: list[date] = Field(default_factory=list, max_length=WEEKLY_REPORT_DATES_MAX)
    include_incomplete: bool = False
    only_my_commits: bool = True


class WeeklyReportTaskFileOut(BaseModel):
    id: int
    name: str
    source: str
    readable: bool = False


class WeeklyReportTaskOut(BaseModel):
    id: int
    project_id: int | None
    project_name: str
    title: str
    detail: str
    priority: Priority
    due_date: date | None = None
    status: TaskStatus
    completed_at: str | None = None
    completed_date: str = ""
    files: list[WeeklyReportTaskFileOut] = Field(default_factory=list)


class WeeklyReportFolderFileOut(BaseModel):
    rel: str
    name: str
    date: str
    kind: str
    readable: bool = False


class WeeklyReportGitFileOut(BaseModel):
    path: str
    added: int | None = None
    deleted: int | None = None


class WeeklyReportGitCommitOut(BaseModel):
    hash: str
    short_hash: str
    date: str
    subject: str
    body: str = ""
    files: list[WeeklyReportGitFileOut] = Field(default_factory=list)
    file_count: int = 0
    files_truncated: bool = False
    files_summary: str = ""


class WeeklyReportGitProjectOut(BaseModel):
    project_id: int
    project_name: str
    git_repo_path: str = ""
    kind: str = "git"
    warning: str = ""
    commits: list[WeeklyReportGitCommitOut] = Field(default_factory=list)
    files: list[WeeklyReportFolderFileOut] = Field(default_factory=list)


class WeeklyReportTasksOut(BaseModel):
    tasks: list[WeeklyReportTaskOut]
    incomplete_tasks: list[WeeklyReportTaskOut] = Field(default_factory=list)
    git_projects: list[WeeklyReportGitProjectOut] = Field(default_factory=list)


class WeeklyReportGitSelect(BaseModel):
    project_id: int
    hashes: list[str] = Field(default_factory=list, max_length=WEEKLY_REPORT_GIT_HASHES_MAX)


class WeeklyReportFolderSelect(BaseModel):
    project_id: int
    paths: list[str] = Field(default_factory=list, max_length=WEEKLY_REPORT_FILES_MAX)
    read_paths: list[str] = Field(default_factory=list, max_length=WEEKLY_REPORT_FILES_MAX)


class UnassignedFolderUpdate(BaseModel):
    path: str = Field(default="", max_length=GIT_REPO_PATH_MAX)

    @field_validator("path")
    @classmethod
    def path_ok(cls, value: str) -> str:
        return value.strip()


class UnassignedFolderOut(BaseModel):
    path: str = ""


class TaskFileCreate(BaseModel):
    path: str = Field(min_length=1, max_length=GIT_REPO_PATH_MAX)

    @field_validator("path")
    @classmethod
    def path_ok(cls, value: str) -> str:
        return _strip_required(value, "文件路径")


class TaskFileOut(BaseModel):
    id: int
    task_id: int
    path: str
    name: str
    source: str
    exists: bool = True


class WeeklyReportPromptUpdate(BaseModel):
    weekly_report_prompt: str = Field(default="", max_length=WEEKLY_REPORT_PROMPT_MAX)

    @field_validator("weekly_report_prompt")
    @classmethod
    def prompt_ok(cls, value: str) -> str:
        return value.strip()


class WeeklyReportPromptOut(BaseModel):
    weekly_report_prompt: str


class WeeklyReportGenerateRequest(BaseModel):
    task_ids: list[int] = Field(default_factory=list, max_length=WEEKLY_REPORT_TASK_IDS_MAX)
    include_incomplete: bool = False
    prompt: str = Field(default="", max_length=WEEKLY_REPORT_PROMPT_MAX)
    mode: WeeklyReportMode
    git_commits: list[WeeklyReportGitSelect] = Field(default_factory=list)
    folder_files: list[WeeklyReportFolderSelect] = Field(default_factory=list)
    task_file_read_ids: list[int] = Field(default_factory=list, max_length=WEEKLY_REPORT_FILES_MAX)
    dates: list[date] = Field(default_factory=list, max_length=WEEKLY_REPORT_DATES_MAX)
    only_my_commits: bool = True

    @field_validator("prompt")
    @classmethod
    def prompt_ok(cls, value: str) -> str:
        return value.strip()

    @field_validator("task_ids")
    @classmethod
    def task_ids_ok(cls, value: list[int]) -> list[int]:
        return [int(item) for item in value]


class WeeklyReportGenerateOut(BaseModel):
    text: str
