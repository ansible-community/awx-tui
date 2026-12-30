"""Tests for filtering and loading more jobs in HistoricJobsScreen."""

from types import SimpleNamespace

import pytest
from textual.app import App
from textual.widgets import DataTable, Input, Static

from awx_tui.screens.historic_jobs import HistoricJobsScreen


def _make_job(job_id: int, status: str, name: str = "Deploy") -> dict:
    return {
        "id": job_id,
        "name": f"{name} {job_id}",
        "status": status,
        "type": "job",
        "playbook": "site.yml",
        "forks": 5,
        "job_slice_count": 1,
        "finished": "2026-12-28T10:00:00Z",
        "summary_fields": {
            "created_by": {"username": "admin"},
            "organization": {"name": "Default"},
            "project": {"name": "proj"},
            "job_template": {"name": "tmpl"},
            "inventory": {"name": "inv"},
            "execution_environment": {"name": "ee"},
        },
    }


class _FakeClient:
    def __init__(self, pages: list[dict]):
        self.pages = pages
        self.calls: list[tuple[str, dict]] = []

    async def get(self, endpoint: str, params: dict | None = None) -> dict:
        params = params or {}
        self.calls.append((endpoint, dict(params)))
        if endpoint == "/api/v2/unified_jobs/":
            if params.get("status__in") == "pending,waiting,running":
                return {"results": [], "next": None}
            page = params.get("page", 1)
            if 1 <= page <= len(self.pages):
                return self.pages[page - 1]
            return {"results": [], "next": None}
        if endpoint == "/api/v2/instances/":
            return {"results": []}
        return {"results": [], "next": None}


class _DummyApp(App):
    def __init__(self, client: _FakeClient):
        super().__init__()
        self.client = client
        self.app_config = SimpleNamespace(
            instances={},
            preferences={
                "historic_jobs_initial_page_size": 2,
                "historic_jobs_load_more_size": 2,
                "historic_jobs_top_panel_refresh": 0,
                "historic_jobs_table_refresh_interval": 0,
            },
        )
        self.instance_manager = SimpleNamespace(
            current_instance="test",
            get_current_client=lambda: self.client,
        )
        self.notifications: list[str] = []

    def _update_title(self) -> None:
        pass

    def notify(self, message: str, *args, **kwargs) -> None:
        self.notifications.append(str(message))


@pytest.mark.asyncio
async def test_filter_with_zero_matches_shows_empty_table():
    client = _FakeClient(
        [
            {
                "results": [_make_job(1, "successful"), _make_job(2, "successful")],
                "next": "/api/v2/unified_jobs/?page=2",
            }
        ]
    )
    app = _DummyApp(client)
    async with app.run_test() as pilot:
        screen = HistoricJobsScreen()
        await app.push_screen(screen)
        await pilot.pause(0.2)

        table = screen.query_one("#jobs-table", DataTable)
        assert table.row_count == 2

        filter_input = screen.query_one("#filter-input", Input)
        filter_input.value = "status:failed"
        await pilot.pause(0.1)

        assert table.row_count == 0
        header = str(screen.query_one("#jobs-header", Static).render())
        assert "HISTORIC JOBS (0/2)" in header


@pytest.mark.asyncio
async def test_load_more_after_filtering_and_focus_handling():
    client = _FakeClient(
        [
            {
                "results": [_make_job(10, "successful"), _make_job(9, "successful")],
                "next": "/api/v2/unified_jobs/?page=2",
            },
            {
                "results": [_make_job(8, "failed"), _make_job(7, "successful")],
                "next": None,
            },
        ]
    )
    app = _DummyApp(client)
    async with app.run_test() as pilot:
        screen = HistoricJobsScreen()
        await app.push_screen(screen)
        await pilot.pause(0.2)

        filter_input = screen.query_one("#filter-input", Input)
        table = screen.query_one("#jobs-table", DataTable)

        # Focus filter, type status:failed, then press Enter to return to table
        filter_input.focus()
        await pilot.pause(0.05)
        filter_input.value = "status:failed"
        await pilot.pause(0.05)
        assert table.row_count == 0

        # Escape while filter is focused returns focus to table instead of popping screen
        await pilot.press("escape")
        await pilot.pause(0.05)
        assert app.screen is screen
        assert table.has_focus

        # Pressing 'm' loads page 2 while preserving the active filter
        await pilot.press("m")
        await pilot.pause(0.2)
        assert table.row_count == 1
        assert table.get_row_at(0)[0] == "8"
        header = str(screen.query_one("#jobs-header", Static).render())
        assert "HISTORIC JOBS (1/4)" in header
        assert any("1/4 matching" in note for note in app.notifications)

        # No more pages available: pressing 'm' does not issue another fetch
        calls_before = len(client.calls)
        await pilot.press("m")
        await pilot.pause(0.1)
        assert len(client.calls) == calls_before
        assert any("No more jobs to load" in note for note in app.notifications)

        # Pressing Enter in filter input also returns focus to table
        filter_input.focus()
        await pilot.pause(0.05)
        await pilot.press("enter")
        await pilot.pause(0.05)
        assert table.has_focus

        # Escape while table is focused pops the screen as before
        await pilot.press("escape")
        await pilot.pause(0.05)
        assert app.screen is not screen
