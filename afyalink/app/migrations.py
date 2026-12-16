"""Small idempotent migrations for the prototype's SQLite/Postgres databases."""
from sqlalchemy import inspect, text
from .database import engine


def run_migrations():
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        if "readings" in tables:
            columns = {column["name"] for column in inspector.get_columns("readings")}
            if "reading_type" not in columns:
                connection.execute(text(
                    "ALTER TABLE readings ADD COLUMN reading_type VARCHAR NOT NULL DEFAULT 'random'"
                ))
        if "advice_templates" in tables:
            columns = {column["name"] for column in inspector.get_columns("advice_templates")}
            if "reading_type" not in columns:
                connection.execute(text(
                    "ALTER TABLE advice_templates ADD COLUMN reading_type VARCHAR NOT NULL DEFAULT 'random'"
                ))
        if "insulin_schedules" in tables:
            columns = {column["name"] for column in inspector.get_columns("insulin_schedules")}
            if "diet_notes" not in columns:
                connection.execute(text("ALTER TABLE insulin_schedules ADD COLUMN diet_notes TEXT"))
