import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.schema import CreateSchema, DropSchema

from app.api.dependencies import throttle_auth
from app.core.config import Settings
from app.core.database import build_engine
from app.main import create_app

POSTGRES = os.getenv("FLOWFORGE_TEST_POSTGRES") == "1"
REDIS = os.getenv("FLOWFORGE_TEST_REDIS") == "1"


@pytest.fixture
def settings(tmp_path):
    if not POSTGRES:
        yield Settings(database_url=f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}")
        return

    base_settings = Settings()
    base_url = base_settings.sqlalchemy_url()
    schema = f"test_{uuid4().hex}"
    engine = build_engine(base_url)
    with engine.begin() as db:
        db.execute(CreateSchema(schema))
    try:
        from sqlalchemy import make_url

        test_url = make_url(base_url).update_query_dict({"options": f"-c search_path={schema}"})
        yield Settings(database_url=test_url.render_as_string(hide_password=False))
    finally:
        with engine.begin() as db:
            db.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def migrated(settings):
    engine = build_engine(settings.sqlalchemy_url())
    config = Config("alembic.ini")
    try:
        with engine.connect() as connection:
            if POSTGRES:
                assert connection.scalar(text("SELECT current_schema()")).startswith("test_")
                connection.rollback()
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield config
    finally:
        engine.dispose()


@pytest.fixture
def client(settings, migrated):
    settings.session_cookie_secure = True
    settings.auth_attempts_per_minute = 100
    app = create_app(settings)
    if not REDIS:
        app.dependency_overrides[throttle_auth] = lambda: None
    with TestClient(app, base_url="https://testserver", client=(uuid4().hex, 50000)) as client:
        yield client
