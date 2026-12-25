from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from app.core.logging_setup import setup_logging
from app.core.paths import accounts_path, log_path, vault_path
from app.services import git_reader
from tests.conftest import TEST_PASSWORD
from tests.test_weekly_report import _patch_llm

SECRET_PATH_MARKER = "git-weekly-secret-repo-xyz"
SECRET_AUTHOR = "GitAuthorMarkerXYZ"
SECRET_EMAIL = "git-author-marker-xyz@example.test"
SECRET_SUBJECT = "GitSubjectMarkerXYZ"
SECRET_BODY = "GitBodyMarkerXYZ"
SECRET_FILE = "secret_file_marker_xyz.txt"
OTHER_AUTHOR = "OtherAuthorXYZ"
OTHER_EMAIL = "other-author-xyz@example.test"


def _git_available() -> bool:
    try:
        completed = subprocess.run(
            ["git", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            shell=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return completed.returncode == 0


pytestmark = pytest.mark.skipif(not _git_available(), reason="git is required")


def _run_git(repo: Path, *args: str, env: dict[str, str] | None = None) -> None:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
        shell=False,
        env=merged,
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout or "git command failed")


def _init_repo(path: Path, name: str = "Repo User", email: str = "repo-user@example.test") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _run_git(path, "init", "-b", "master")
    _run_git(path, "config", "user.name", name)
    _run_git(path, "config", "user.email", email)
    _run_git(path, "config", "commit.gpgsign", "false")
    return path


def _commit(
    repo: Path,
    message: str,
    files: dict[str, str],
    *,
    day: str,
    name: str | None = None,
    email: str | None = None,
) -> str:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        _run_git(repo, "add", relative)
    env = {
        "GIT_AUTHOR_DATE": f"{day}T12:00:00",
        "GIT_COMMITTER_DATE": f"{day}T12:00:00",
    }
    if name:
        env["GIT_AUTHOR_NAME"] = name
        env["GIT_COMMITTER_NAME"] = name
    if email:
        env["GIT_AUTHOR_EMAIL"] = email
        env["GIT_COMMITTER_EMAIL"] = email
    _run_git(repo, "commit", "-m", message, env=env)
    hashed = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=True,
        shell=False,
    )
    return hashed.stdout.strip()


def _bind_project(client, repo: Path, name: str = "Git 项目") -> dict:
    created = client.post(
        "/api/projects",
        json={"name": name, "git_repo_path": str(repo)},
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_validate_git_repo_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = _init_repo(tmp_path / "valid-repo")
    valid = git_reader.validate_git_repo(str(repo))
    assert valid["ok"] is True
    assert Path(valid["root"]).resolve() == repo.resolve()

    plain = tmp_path / "plain-dir"
    plain.mkdir()
    not_repo = git_reader.validate_git_repo(str(plain))
    assert not_repo["ok"] is False
    assert "Git" in not_repo["message"]

    missing = git_reader.validate_git_repo(str(tmp_path / "missing-dir"))
    assert missing["ok"] is False
    assert "不存在" in missing["message"] or "移动" in missing["message"]

    def boom(*_args, **_kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(git_reader.subprocess, "run", boom)
    no_git = git_reader.validate_git_repo(str(repo))
    assert no_git["ok"] is False
    assert "未安装" in no_git["message"]


def test_list_commits_all_branches_no_merges_and_local_dates(tmp_path: Path):
    repo = _init_repo(tmp_path / "branch-repo")
    first = _commit(repo, "master one", {"a.txt": "a\n"}, day="2026-12-20")
    _run_git(repo, "checkout", "-b", "feature")
    feature = _commit(repo, "feature only", {"b.txt": "b\n"}, day="2026-12-21")
    _run_git(repo, "checkout", "master")
    _commit(repo, "master two", {"c.txt": "c\n"}, day="2026-12-22")
    _run_git(
        repo,
        "merge",
        "--no-ff",
        "-m",
        "merge feature",
        "feature",
        env={
            "GIT_AUTHOR_DATE": "2026-12-22T15:00:00",
            "GIT_COMMITTER_DATE": "2026-12-22T15:00:00",
        },
    )

    listed = git_reader.list_commits(
        str(repo),
        ["2026-12-20", "2026-12-21", "2026-12-22"],
        only_my_commits=False,
    )
    assert listed["ok"] is True
    hashes = {item["hash"] for item in listed["commits"]}
    subjects = {item["subject"] for item in listed["commits"]}
    assert first in hashes
    assert feature in hashes
    assert "feature only" in subjects
    assert "merge feature" not in subjects
    assert all("diff --git" not in json.dumps(item) for item in listed["commits"])
    by_day = {item["hash"]: item["date"] for item in listed["commits"]}
    assert by_day[feature] == "2026-12-21"

    only_feature_day = git_reader.list_commits(
        str(repo),
        ["2026-12-21"],
        only_my_commits=False,
    )
    assert [item["hash"] for item in only_feature_day["commits"]] == [feature]


def test_list_commits_truncates_files_and_hides_diff(tmp_path: Path):
    repo = _init_repo(tmp_path / "many-files")
    files = {f"file_{index:02d}.txt": f"{index}\n" for index in range(16)}
    commit_hash = _commit(repo, "many files", files, day="2026-12-23")
    listed = git_reader.list_commits(
        str(repo),
        ["2026-12-23"],
        only_my_commits=False,
    )
    assert listed["ok"] is True
    assert len(listed["commits"]) == 1
    item = listed["commits"][0]
    assert item["hash"] == commit_hash
    assert item["file_count"] == 16
    assert item["files_truncated"] is True
    assert len(item["files"]) == 15
    assert "...等共 16 个文件" in item["files_summary"]
    blob = json.dumps(item, ensure_ascii=False)
    assert "diff --git" not in blob
    assert "@@" not in blob


def test_author_or_match_and_fallback(tmp_path: Path):
    repo = _init_repo(tmp_path / "authors", name="Repo Owner", email="owner@example.test")
    mine_name = _commit(
        repo,
        "name match",
        {"n.txt": "n\n"},
        day="2026-12-21",
        name="Zhang San",
        email="other@example.test",
    )
    mine_email = _commit(
        repo,
        "email match",
        {"e.txt": "e\n"},
        day="2026-12-21",
        name="Someone Else",
        email="Me@Example.TEST",
    )
    other = _commit(
        repo,
        "other person",
        {"o.txt": "o\n"},
        day="2026-12-21",
        name=OTHER_AUTHOR,
        email=OTHER_EMAIL,
    )
    names = "zhang san, extra-id"
    emails = "me@example.test\nsecond@example.test"
    matched = git_reader.list_commits(
        str(repo),
        ["2026-12-21"],
        only_my_commits=True,
        author_names=names,
        author_emails=emails,
    )
    hashes = {item["hash"] for item in matched["commits"]}
    assert hashes == {mine_name, mine_email}
    assert other not in hashes

    all_commits = git_reader.list_commits(
        str(repo),
        ["2026-12-21"],
        only_my_commits=False,
        author_names=names,
        author_emails=emails,
    )
    assert {item["hash"] for item in all_commits["commits"]} == {
        mine_name,
        mine_email,
        other,
    }

    fallback_repo = _init_repo(
        tmp_path / "fallback",
        name="Repo Owner",
        email="owner@example.test",
    )
    owned = _commit(
        fallback_repo,
        "from local config",
        {"f.txt": "f\n"},
        day="2026-12-21",
        name="Repo Owner",
        email="owner@example.test",
    )
    _commit(
        fallback_repo,
        "stranger",
        {"s.txt": "s\n"},
        day="2026-12-21",
        name=OTHER_AUTHOR,
        email=OTHER_EMAIL,
    )
    fallback = git_reader.list_commits(
        str(fallback_repo),
        ["2026-12-21"],
        only_my_commits=True,
        author_names="",
        author_emails="",
    )
    assert [item["hash"] for item in fallback["commits"]] == [owned]


def test_project_bind_and_invalid_path(client, tmp_path: Path):
    repo = _init_repo(tmp_path / "bind-repo")
    created = _bind_project(client, repo)
    assert created["git_repo_path"]
    assert Path(created["git_repo_path"]).resolve() == repo.resolve()

    plain = tmp_path / "not-git"
    plain.mkdir()
    accepted = client.patch(
        f"/api/projects/{created['id']}",
        json={"git_repo_path": str(plain)},
    )
    assert accepted.status_code == 200
    assert Path(accepted.json()["git_repo_path"]).resolve() == plain.resolve()

    rejected = client.patch(
        f"/api/projects/{created['id']}",
        json={"git_repo_path": str(tmp_path / "missing-folder")},
    )
    assert rejected.status_code == 400
    assert "不存在" in rejected.json()["detail"]

    cleared = client.patch(
        f"/api/projects/{created['id']}",
        json={"git_repo_path": ""},
    )
    assert cleared.status_code == 200
    assert cleared.json()["git_repo_path"] == ""


def test_settings_git_authors_not_cleared_by_llm_save(client):
    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": "",
            "llm_model": "",
            "llm_supports_vision": False,
            "git_author_names": SECRET_AUTHOR,
            "git_author_emails": SECRET_EMAIL,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["git_author_names"] == SECRET_AUTHOR
    llm_only = client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://example.test/v1",
            "llm_api_key": "secret-key",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    assert llm_only.status_code == 200
    again = client.get("/api/settings").json()
    assert again["git_author_names"] == SECRET_AUTHOR
    assert again["git_author_emails"] == SECRET_EMAIL
    cleared_llm = client.put(
        "/api/settings",
        json={
            "llm_base_url": "",
            "llm_api_key": "",
            "llm_model": "",
            "llm_supports_vision": False,
        },
    )
    assert cleared_llm.status_code == 200
    kept = client.get("/api/settings").json()
    assert kept["git_author_names"] == SECRET_AUTHOR
    assert kept["llm_configured"] is False


def test_weekly_git_dates_tasks_and_warnings(client, tmp_path: Path):
    repo = _init_repo(tmp_path / "weekly-repo")
    day = "2026-12-21"
    commit_hash = _commit(
        repo,
        SECRET_SUBJECT,
        {SECRET_FILE: "hello\n"},
        day=day,
        name="Repo User",
        email="repo-user@example.test",
    )
    project = _bind_project(client, repo, name="周报 Git")
    dates = client.get(
        "/api/weekly-report/dates",
        params={"start": "2026-12-20", "end": "2026-12-22"},
    )
    assert dates.status_code == 200
    by_date = {item["date"]: item for item in dates.json()["dates"]}
    assert day in by_date
    assert by_date[day]["git_count"] >= 1
    assert by_date[day]["count"] == 0

    listed = client.post(
        "/api/weekly-report/tasks",
        json={"dates": [day], "only_my_commits": True},
    )
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["tasks"] == []
    git_projects = payload["git_projects"]
    assert len(git_projects) == 1
    assert git_projects[0]["project_id"] == project["id"]
    hashes = [item["hash"] for item in git_projects[0]["commits"]]
    assert commit_hash in hashes
    assert SECRET_SUBJECT in json.dumps(git_projects, ensure_ascii=False)
    assert "diff --git" not in json.dumps(payload)

    missing = tmp_path / "gone-repo"
    gone = _bind_project(client, _init_repo(missing), name="失效仓库")
    shutil.rmtree(gone["git_repo_path"])
    warned = client.post(
        "/api/weekly-report/tasks",
        json={"dates": [day], "only_my_commits": False},
    )
    warnings = {
        item["project_id"]: item["warning"] for item in warned.json()["git_projects"]
    }
    assert warnings[gone["id"]]
    assert any(item["commits"] for item in warned.json()["git_projects"] if item["project_id"] == project["id"])


def test_generate_git_only_plain_and_ai(client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = _init_repo(tmp_path / "generate-repo")
    day = "2026-12-21"
    commit_hash = _commit(
        repo,
        SECRET_SUBJECT,
        {"ok.txt": "ok\n"},
        day=day,
    )
    project = _bind_project(client, repo, name="仅提交项目")
    plain = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "git_commits": [{"project_id": project["id"], "hashes": [commit_hash]}],
            "dates": [day],
            "only_my_commits": False,
            "mode": "plain",
        },
    )
    assert plain.status_code == 200
    text = plain.json()["text"]
    assert SECRET_SUBJECT in text
    assert "仅提交项目" in text
    assert "Git 提交" in text

    ignored = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "git_commits": [
                {
                    "project_id": project["id"],
                    "hashes": ["deadbeefdeadbeefdeadbeefdeadbeefdeadbeef", "not-a-hash"],
                }
            ],
            "dates": [day],
            "mode": "plain",
        },
    )
    assert ignored.status_code == 400

    client.put(
        "/api/settings",
        json={
            "llm_base_url": "https://weekly-llm.example.test/v1",
            "llm_api_key": "sk-weekly-secret-key-xyz",
            "llm_model": "demo-model",
            "llm_supports_vision": False,
        },
    )
    captured: dict = {}
    _patch_llm(monkeypatch, captured, content="AI Git 周报")
    generated = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "git_commits": [{"project_id": project["id"], "hashes": [commit_hash]}],
            "dates": [day],
            "only_my_commits": False,
            "prompt": "",
            "mode": "ai",
        },
    )
    assert generated.status_code == 200
    assert generated.json()["text"] == "AI Git 周报"
    assert SECRET_SUBJECT in captured["messages"][1]["content"]


def test_git_secrets_stay_out_of_plaintext_and_logs(
    client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    setup_logging(debug=False)
    repo = _init_repo(
        tmp_path / SECRET_PATH_MARKER,
        name=SECRET_AUTHOR,
        email=SECRET_EMAIL,
    )
    day = date.today().isoformat()
    commit_hash = _commit(
        repo,
        f"{SECRET_SUBJECT}\n\n{SECRET_BODY}",
        {SECRET_FILE: "secret-content-should-not-be-read\n"},
        day=day,
        name=SECRET_AUTHOR,
        email=SECRET_EMAIL,
    )
    saved = client.put(
        "/api/settings",
        json={
            "llm_base_url": "",
            "llm_model": "",
            "llm_supports_vision": False,
            "git_author_names": SECRET_AUTHOR,
            "git_author_emails": SECRET_EMAIL,
        },
    )
    assert saved.status_code == 200
    project = _bind_project(client, repo, name="加密项目")
    listed = client.post(
        "/api/weekly-report/tasks",
        json={"dates": [day], "only_my_commits": True},
    )
    assert listed.status_code == 200
    generated = client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "git_commits": [{"project_id": project["id"], "hashes": [commit_hash]}],
            "dates": [day],
            "mode": "plain",
        },
    )
    assert generated.status_code == 200

    store = json.loads(accounts_path().read_text(encoding="utf-8"))
    account_id = str(store["accounts"][0]["id"])
    accounts_raw = accounts_path().read_bytes()
    vault_raw = vault_path(account_id).read_bytes()
    path_marker = str(repo).encode("utf-8")
    for blob in (accounts_raw, vault_raw):
        assert SECRET_AUTHOR.encode("utf-8") not in blob
        assert SECRET_EMAIL.encode("utf-8") not in blob
        assert SECRET_SUBJECT.encode("utf-8") not in blob
        assert SECRET_FILE.encode("utf-8") not in blob
        assert path_marker not in blob
        assert SECRET_PATH_MARKER.encode("utf-8") not in blob

    def boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="git", timeout=10)

    monkeypatch.setattr(git_reader.subprocess, "run", boom)
    timed_out = client.post(
        "/api/weekly-report/tasks",
        json={"dates": [day], "only_my_commits": True},
    )
    assert timed_out.status_code == 200
    log_text = log_path().read_text(encoding="utf-8") if log_path().exists() else ""
    assert SECRET_AUTHOR not in log_text
    assert SECRET_EMAIL not in log_text
    assert SECRET_SUBJECT not in log_text
    assert SECRET_BODY not in log_text
    assert SECRET_FILE not in log_text
    assert str(repo) not in log_text
    assert SECRET_PATH_MARKER not in log_text


def test_git_weekly_requires_login(raw_client):
    assert raw_client.get("/api/weekly-report/dates").status_code == 401
    assert raw_client.post(
        "/api/weekly-report/tasks",
        json={"dates": [], "only_my_commits": True},
    ).status_code == 401


def test_foreign_project_hash_ignored(raw_client, tmp_path: Path):
    alice_repo = _init_repo(tmp_path / "alice-repo")
    bob_repo = _init_repo(tmp_path / "bob-repo")
    day = "2026-12-21"
    alice_hash = _commit(alice_repo, "alice commit", {"a.txt": "a\n"}, day=day)
    _commit(bob_repo, "bob commit", {"b.txt": "b\n"}, day=day)

    alice = raw_client.post(
        "/api/auth/register",
        json={
            "username": "alice-git",
            "password": TEST_PASSWORD,
            "password_confirm": TEST_PASSWORD,
        },
    )
    assert alice.status_code == 200
    alice_project = _bind_project(raw_client, alice_repo, name="Alice Git")
    raw_client.post("/api/auth/logout")

    bob = raw_client.post(
        "/api/auth/register",
        json={
            "username": "bob-git",
            "password": TEST_PASSWORD,
            "password_confirm": TEST_PASSWORD,
        },
    )
    assert bob.status_code == 200
    bob_project = _bind_project(raw_client, bob_repo, name="Bob Git")
    stolen = raw_client.post(
        "/api/weekly-report/generate",
        json={
            "task_ids": [],
            "git_commits": [
                {"project_id": alice_project["id"], "hashes": [alice_hash]},
                {"project_id": bob_project["id"], "hashes": [alice_hash]},
            ],
            "dates": [day],
            "only_my_commits": False,
            "mode": "plain",
        },
    )
    assert stolen.status_code == 400
