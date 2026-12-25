"""内存中的 Agent 任务运行器：串行执行、记录进度、支持取消。"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from app.agent.file_changes import DirSnapshot, FileChange, diff_snapshots, take_snapshot
from app.agent.harness import (
    HarnessError,
    HarnessLoginError,
    HarnessStartError,
    RunOptions,
)
from app.agent.session_publish import clip_session_title
from app.agent.registry import get_harness
from app.core.logging_setup import get_logger

FilesCallback = Callable[[int, list[FileChange]], None]

STATUS_IDLE = "idle"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
JOB_TIMEOUT_S = 15 * 60
START_RETRY_LIMIT = 1
START_RETRY_DELAY_S = 2.0
PROGRESS_TEXT_MAX = 240
RESULT_TEXT_MAX = 4000
BUSY_DETAIL = "已有任务在执行，请等当前任务结束"
MISSING_HARNESS_DETAIL = "没有可用的 Agent"
CANCELLED_DETAIL = "已取消"
TIMEOUT_DETAIL = "执行超时，已停止"
LOGIN_PROGRESS_DETAIL = "已打开浏览器，请在浏览器中完成 WorkBuddy 登录，登录后会自动继续"
LOGIN_RETRY_PROGRESS_DETAIL = "登录成功，正在重新启动…"


class AgentJobRunner:
    """同一时间只跑一个 harness 任务。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel_requested = False
        self._status = STATUS_IDLE
        self._harness_id = ""
        self._harness_name = ""
        self._progress = ""
        self._tool_name = ""
        self._result = ""
        self._detail = ""
        self._cwd = ""
        self._task_id: int | None = None
        self._options = RunOptions()
        self._session_id = ""
        self._session_title = ""
        self._can_open_session = False
        self._task_jobs: dict[int, dict[str, Any]] = {}
        self._history_cleared = False

    def snapshot(self) -> dict[str, Any]:
        """返回当前任务状态，供卡片轮询。"""
        with self._lock:
            return self._current_snapshot_locked()

    def task_jobs_snapshot(self) -> dict[str, dict[str, Any]]:
        """返回各任务最近一次执行；正在跑的任务用当前进度覆盖。"""
        with self._lock:
            if self._history_cleared:
                return {}
            items = {str(task_id): dict(snap) for task_id, snap in self._task_jobs.items()}
            if self._task_id is not None:
                items[str(self._task_id)] = self._current_snapshot_locked()
            return items

    def start(
        self,
        harness_id: str,
        prompt: str,
        cwd: str,
        task_id: int | None = None,
        options: RunOptions | None = None,
        on_success: Callable[[str], int | None] | None = None,
        on_files: FilesCallback | None = None,
    ) -> dict[str, Any]:
        """启动一次任务；已有任务在跑时拒绝。

        on_success 在成功且未被取消时调用，返回新记下的任务 id（没有则返回 None）。
        on_files 在结束时带着本次新建、修改的文件和任务 id 调用。
        """
        harness = get_harness(harness_id)
        if harness is None:
            return {"ok": False, "detail": MISSING_HARNESS_DETAIL}
        info = harness.detect()
        if not info.available:
            return {"ok": False, "detail": info.note or MISSING_HARNESS_DETAIL}
        with self._lock:
            if self._status == STATUS_RUNNING:
                return {"ok": False, "detail": BUSY_DETAIL, "busy": True}
            self._history_cleared = False
            self._cancel_requested = False
            self._status = STATUS_RUNNING
            self._harness_id = harness.harness_id
            self._harness_name = harness.display_name
            self._progress = "正在启动…"
            self._tool_name = ""
            self._result = ""
            self._detail = ""
            self._cwd = cwd
            self._task_id = task_id
            self._options = options if options is not None else RunOptions()
            self._session_id = ""
            self._session_title = clip_session_title(self._options.session_title)
            self._can_open_session = False
        run_options = replace(self._options, session_title=self._session_title)
        worker = threading.Thread(
            target=self._run_job,
            args=(harness, prompt, cwd, run_options, on_success, on_files),
            name="agent-job",
            daemon=True,
        )
        with self._lock:
            self._thread = worker
        worker.start()
        return {"ok": True, "status": STATUS_RUNNING}

    def cancel(self) -> dict[str, Any]:
        """请求取消当前任务。"""
        with self._lock:
            running = self._status == STATUS_RUNNING
            harness_id = self._harness_id
            self._cancel_requested = True
        if not running:
            return {"ok": True, "status": self.snapshot()["status"]}
        harness = get_harness(harness_id)
        if harness is not None:
            harness.cancel()
        return {"ok": True, "status": STATUS_RUNNING}

    def _run_job(
        self,
        harness: Any,
        prompt: str,
        cwd: str,
        options: RunOptions,
        on_success: Callable[[str], int | None] | None = None,
        on_files: FilesCallback | None = None,
    ) -> None:
        before = take_snapshot(cwd) if on_files is not None else None
        try:
            result = self._run_with_login_retry(harness, prompt, cwd, options)
        except HarnessError as exc:
            self._remember_session(harness, cwd)
            self._record_files(on_files, before, cwd, None)
            self._finish_error(exc.detail)
            return
        except Exception:
            get_logger().exception("agent_job_failed")
            self._remember_session(harness, cwd)
            self._record_files(on_files, before, cwd, None)
            self._finish_error("Agent 执行失败")
            return
        self._remember_session(harness, cwd)
        recorded_task_id = None if self._is_cancel_requested() else self._record_success(on_success, result)
        self._record_files(on_files, before, cwd, recorded_task_id)
        self._finish_success(result, recorded_task_id)

    def _record_files(
        self,
        on_files: FilesCallback | None,
        before: DirSnapshot | None,
        cwd: str,
        recorded_task_id: int | None,
    ) -> None:
        """结束时比较前后快照，把变动的文件交给调用方记到任务上；失败只记日志。"""
        if on_files is None or before is None:
            return
        with self._lock:
            task_id = self._task_id if self._task_id is not None else recorded_task_id
        if task_id is None:
            return
        try:
            changes = diff_snapshots(before, take_snapshot(cwd))
            if changes:
                on_files(task_id, changes)
        except Exception:
            get_logger().exception("agent_job_files_failed")

    def _record_success(
        self,
        on_success: Callable[[str], int | None] | None,
        result: str,
    ) -> int | None:
        """成功后让调用方记账；失败只记日志，不影响任务结果。"""
        if on_success is None:
            return None
        try:
            return on_success(str(result or "").strip())
        except Exception:
            get_logger().exception("agent_job_record_failed")
            return None

    def _run_with_login_retry(
        self,
        harness: Any,
        prompt: str,
        cwd: str,
        options: RunOptions,
    ) -> str:
        """首次遇到登录错误时自动完成登录并重试原任务一次。"""
        login_attempted = False
        while True:
            if self._is_cancel_requested():
                raise HarnessError(CANCELLED_DETAIL)
            try:
                return self._run_with_start_retry(harness, prompt, cwd, options)
            except HarnessLoginError:
                login = getattr(harness, "open_login", None)
                if login_attempted or not callable(login):
                    raise
                login_attempted = True
                self._on_progress("text", LOGIN_PROGRESS_DETAIL)
                try:
                    login()
                except HarnessError:
                    if self._is_cancel_requested():
                        raise HarnessError(CANCELLED_DETAIL) from None
                    raise
                if self._is_cancel_requested():
                    raise HarnessError(CANCELLED_DETAIL)
                self._on_progress("text", LOGIN_RETRY_PROGRESS_DETAIL)

    def _run_with_start_retry(
        self,
        harness: Any,
        prompt: str,
        cwd: str,
        options: RunOptions,
    ) -> str:
        attempts = 0
        while True:
            if self._is_cancel_requested():
                raise HarnessError(CANCELLED_DETAIL)
            try:
                return self._run_once(harness, prompt, cwd, options)
            except HarnessStartError:
                if attempts >= START_RETRY_LIMIT:
                    raise
                attempts += 1
                time.sleep(START_RETRY_DELAY_S)

    def _run_once(self, harness: Any, prompt: str, cwd: str, options: RunOptions) -> str:
        timed_out = threading.Event()

        def on_timeout() -> None:
            timed_out.set()
            harness.cancel()

        timer = threading.Timer(JOB_TIMEOUT_S, on_timeout)
        timer.daemon = True
        timer.start()
        try:
            result = harness.run(prompt, cwd, self._on_progress, JOB_TIMEOUT_S + 5, options)
        except HarnessError:
            if timed_out.is_set():
                raise HarnessError(TIMEOUT_DETAIL) from None
            raise
        finally:
            timer.cancel()
        if timed_out.is_set():
            raise HarnessError(TIMEOUT_DETAIL)
        return result

    def _on_progress(self, kind: str, text: str) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        with self._lock:
            if kind == "tool":
                self._tool_name = clean[:PROGRESS_TEXT_MAX]
                self._progress = f"正在使用 {self._tool_name}"
                return
            self._progress = clean[:PROGRESS_TEXT_MAX]

    def _finish_success(self, result: str, recorded_task_id: int | None = None) -> None:
        with self._lock:
            if recorded_task_id is not None and self._task_id is None:
                self._task_id = recorded_task_id
            if self._cancel_requested:
                self._status = STATUS_CANCELLED
                self._detail = CANCELLED_DETAIL
                self._progress = CANCELLED_DETAIL
            else:
                self._status = STATUS_SUCCEEDED
                self._result = str(result or "").strip()[:RESULT_TEXT_MAX]
                self._progress = "已完成"
                self._detail = ""
            self._remember_task_job_locked()

    def _finish_error(self, detail: str) -> None:
        with self._lock:
            if self._cancel_requested:
                self._status = STATUS_CANCELLED
                self._detail = CANCELLED_DETAIL
                self._progress = CANCELLED_DETAIL
            else:
                message = str(detail or "Agent 执行失败")
                if message == CANCELLED_DETAIL:
                    self._status = STATUS_CANCELLED
                elif "超时" in message:
                    self._status = STATUS_FAILED
                    message = TIMEOUT_DETAIL
                else:
                    self._status = STATUS_FAILED
                self._detail = message
                self._progress = message
            self._remember_task_job_locked()

    def open_session(self, task_id: int | None = None) -> dict[str, Any]:
        """打开指定任务或当前任务记下的 Agent 会话。"""
        snap = self._session_snapshot(task_id)
        if snap is None:
            return {"ok": False, "detail": "没有可打开的会话"}
        if not snap.get("can_open_session") or not snap.get("session_id"):
            return {"ok": False, "detail": "没有可打开的会话"}
        harness = get_harness(str(snap.get("harness_id") or ""))
        if harness is None:
            return {"ok": False, "detail": "没有可用的 Agent"}
        detail = harness.open_session(str(snap["session_id"]), str(snap.get("cwd") or ""))
        if detail:
            return {"ok": False, "detail": detail}
        return {"ok": True}

    def _session_snapshot(self, task_id: int | None) -> dict[str, Any] | None:
        with self._lock:
            if task_id is None:
                return self._current_snapshot_locked()
            stored = self._task_jobs.get(int(task_id))
            if stored is not None:
                return dict(stored)
            if self._task_id == int(task_id):
                return self._current_snapshot_locked()
        return None

    def clear_task_jobs(self) -> None:
        """退出登录时丢掉按任务保存的执行记录。"""
        with self._lock:
            self._task_jobs.clear()
            self._history_cleared = True

    def _current_snapshot_locked(self) -> dict[str, Any]:
        return {
            "status": self._status,
            "harness_id": self._harness_id,
            "harness_name": self._harness_name,
            "progress": self._progress,
            "tool_name": self._tool_name,
            "result": self._result,
            "detail": self._detail,
            "cwd": self._cwd,
            "task_id": self._task_id,
            "busy": self._status == STATUS_RUNNING,
            "session_id": self._session_id,
            "session_title": self._session_title,
            "can_open_session": self._can_open_session,
        }

    def _remember_session(self, harness: Any, cwd: str) -> None:
        session_id = ""
        getter = getattr(harness, "current_session_id", None)
        if callable(getter):
            session_id = str(getter() or "").strip()
        published = False
        publisher = getattr(harness, "publish_session", None)
        if session_id and callable(publisher):
            try:
                published = bool(publisher(cwd, self._session_title))
            except Exception:
                get_logger().exception("agent_session_publish_failed")
        supports_open = bool(getattr(harness, "supports_session_open", lambda: False)())
        can_open = bool(session_id) and supports_open
        if session_id and supports_open and not published:
            get_logger().error("agent_session_publish_skipped")
        with self._lock:
            self._session_id = session_id
            self._can_open_session = can_open

    def _remember_task_job_locked(self) -> None:
        if self._history_cleared or self._task_id is None:
            return
        self._task_jobs[self._task_id] = self._current_snapshot_locked()

    def _is_cancel_requested(self) -> bool:
        with self._lock:
            return self._cancel_requested


_RUNNER = AgentJobRunner()


def job_snapshot() -> dict[str, Any]:
    """当前任务快照。"""
    return _RUNNER.snapshot()


def start_job(
    harness_id: str,
    prompt: str,
    cwd: str,
    task_id: int | None = None,
    options: RunOptions | None = None,
    on_success: Callable[[str], int | None] | None = None,
    on_files: FilesCallback | None = None,
) -> dict[str, Any]:
    """启动一次 Agent 任务。"""
    return _RUNNER.start(harness_id, prompt, cwd, task_id, options, on_success, on_files)


def open_recorded_session(task_id: int | None = None) -> dict[str, Any]:
    """打开某次任务记下的 Agent 会话。"""
    return _RUNNER.open_session(task_id)


def cancel_job() -> dict[str, Any]:
    """取消当前 Agent 任务。"""
    return _RUNNER.cancel()


def task_jobs_snapshot() -> dict[str, dict[str, Any]]:
    """各任务最近一次执行快照。"""
    return _RUNNER.task_jobs_snapshot()


def clear_task_jobs() -> None:
    """清空按任务保存的执行记录。"""
    _RUNNER.clear_task_jobs()


def reset_job_runner_for_tests() -> None:
    """测试前取消并重置运行器。"""
    global _RUNNER
    _RUNNER.cancel()
    thread = _RUNNER._thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=2)
    _RUNNER = AgentJobRunner()
