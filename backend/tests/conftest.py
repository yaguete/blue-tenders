"""Los tests no leen producción ni llaman al modelo.

`settings` carga el `.env` al importarse. Aquí se vacían las claves antes de que
un test use `get_store()` o el enrich.
"""

import os

os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["RESEND_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""

import pytest

from app.settings import settings

settings.supabase_url = ""
settings.supabase_service_role_key = ""
settings.anthropic_api_key = ""
settings.resend_api_key = ""
settings.deepseek_api_key = ""


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(settings, "supabase_service_role_key", "")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "deepseek_api_key", "")
