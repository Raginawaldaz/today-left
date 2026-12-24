"""桌宠卡片进程内接口。"""

from __future__ import annotations

from datetime import date

from app.pet_card import PetCardApi


def _api() -> tuple[PetCardApi, dict[str, int]]:
    calls = {"open": 0, "close": 0, "changed": 0}
    api = PetCardApi(
        on_open_main=lambda: calls.__setitem__("open", calls["open"] + 1),
        on_close=lambda: calls.__setitem__("close", calls["close"] + 1),
        on_changed=lambda: calls.__setitem__("changed", calls["changed"] + 1),
    )
    return api, calls


def test_card_snapshot_hides_tasks_when_logged_out(raw_client) -> None:
    api, _calls = _api()
    snapshot = api.snapshot()
    assert snapshot["logged_in"] is False
    assert "overdue" not in snapshot


def test_card_quick_add_and_toggle(client) -> None:
    api, calls = _api()
    created = api.quick_add("卡片新增")
    assert created["ok"] is True
    assert created["task"]["due_date"] == date.today().isoformat()
    task_id = created["task"]["id"]
    done = api.set_done(task_id, True)
    assert done["ok"] is True
    assert done["task"]["status"] == "done"
    board = api.snapshot()
    assert board["logged_in"] is True
    assert board["drafts"] == []
    assert [item["title"] for item in board["done_today"]] == ["卡片新增"]
    assert calls["changed"] == 2


def test_card_open_and_close_callbacks(client) -> None:
    api, calls = _api()
    assert api.open_main() == {"ok": True}
    assert api.close_card() == {"ok": True}
    assert calls["open"] == 1
    assert calls["close"] == 1


def test_card_profile_skips_image_when_revision_matches(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TODAY_LEFT_DATA", str(tmp_path))
    from app.pet_profile import revision, save_image, save_name
    from tests.test_pet_profile import png_bytes

    api, _calls = _api()
    current = revision()
    assert api.profile(current) == {"revision": current}
    save_name("团子")
    save_image("idle", png_bytes())
    payload = api.profile(current)
    assert payload["name"] == "团子"
    assert str(payload["avatar"]).startswith("data:image/png;base64,")
    assert api.profile(payload["revision"]) == {"revision": payload["revision"]}
