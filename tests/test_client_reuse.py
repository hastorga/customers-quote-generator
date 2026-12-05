from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from quote_generator import supabase_client


@pytest.fixture()
def factory(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service-key")
    create = MagicMock(side_effect=lambda *_args: MagicMock())
    monkeypatch.setattr(supabase_client, "create_client", create)
    supabase_client._get_client.cache_clear()
    yield create
    supabase_client._get_client.cache_clear()


def test_the_service_client_is_built_once_and_reused(factory):
    assert supabase_client._get_client() is supabase_client._get_client()
    factory.assert_called_once_with("https://project.supabase.co", "service-key")


def test_a_missing_setting_is_not_remembered(factory, monkeypatch):
    monkeypatch.delenv("SUPABASE_SERVICE_KEY")
    with pytest.raises(KeyError):
        supabase_client._get_client()

    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service-key")

    assert supabase_client._get_client() is not None
