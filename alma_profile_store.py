"""Local shared pet profile for the Streamlit app and voice pilot."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

PROFILE_PATH = Path(__file__).resolve().parent / ".streamlit" / "pet_profile.sqlite3"
DEFAULT_PROFILE = {
    "species": "Perro",
    "pet_name": "Max",
    "breed": "Criollo / Mestizo",
    "age": 3.0,
    "sex": "Hembra",
}
STRING_LIMITS = {"species": 60, "pet_name": 50, "breed": 70, "sex": 30}
PROFILE_FIELDS = frozenset((*STRING_LIMITS, "age"))


def _database(path: Path | None = None) -> sqlite3.Connection:
    target = path or PROFILE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target, timeout=5)
    connection.execute(
        """CREATE TABLE IF NOT EXISTS shared_pet_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            profile_json TEXT NOT NULL,
            revision INTEGER NOT NULL,
            profile_complete INTEGER NOT NULL DEFAULT 0
        )"""
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(shared_pet_profile)")}
    if "profile_complete" not in columns:
        connection.execute(
            "ALTER TABLE shared_pet_profile ADD COLUMN profile_complete INTEGER NOT NULL DEFAULT 0"
        )
        row = connection.execute(
            "SELECT id, profile_json FROM shared_pet_profile WHERE id = 1"
        ).fetchone()
        if row:
            profile = json.loads(row[1])
            has_existing_basics = (
                bool(str(profile.get("species", "")).strip())
                and bool(str(profile.get("pet_name", "")).strip())
                and (
                    profile.get("species") != DEFAULT_PROFILE["species"]
                    or profile.get("pet_name") != DEFAULT_PROFILE["pet_name"]
                )
            )
            connection.execute(
                "UPDATE shared_pet_profile SET profile_complete = ? WHERE id = 1",
                (int(has_existing_basics),),
            )
    return connection


def load_shared_profile(path: Path | None = None) -> tuple[dict, int]:
    with closing(_database(path)) as connection:
        row = connection.execute(
            "SELECT profile_json, revision FROM shared_pet_profile WHERE id = 1"
        ).fetchone()
        connection.commit()
    if row is None:
        return DEFAULT_PROFILE.copy(), 0
    return json.loads(row[0]), row[1]


def is_shared_profile_complete(path: Path | None = None) -> bool:
    with closing(_database(path)) as connection:
        row = connection.execute(
            "SELECT profile_complete FROM shared_pet_profile WHERE id = 1"
        ).fetchone()
        connection.commit()
    return bool(row and row[0])


def mark_shared_profile_complete(path: Path | None = None) -> None:
    with closing(_database(path)) as connection:
        row = connection.execute(
            "SELECT profile_json, revision FROM shared_pet_profile WHERE id = 1"
        ).fetchone()
        current = DEFAULT_PROFILE.copy() if row is None else json.loads(row[0])
        if not str(current.get("species", "")).strip() or not str(current.get("pet_name", "")).strip():
            raise ValueError("La especie y el nombre de la mascota son obligatorios.")
        if row is None:
            connection.execute(
                """INSERT INTO shared_pet_profile
                   (id, profile_json, revision, profile_complete)
                   VALUES (1, ?, 0, 1)""",
                (json.dumps(current, ensure_ascii=False),),
            )
        else:
            connection.execute(
                "UPDATE shared_pet_profile SET profile_complete = 1 WHERE id = 1"
            )
        connection.commit()
    try:
        os.chmod(path or PROFILE_PATH, 0o600)
    except OSError:
        pass


def _validated_updates(updates: dict) -> dict:
    if not isinstance(updates, dict):
        raise ValueError("El perfil debe ser un objeto.")
    unknown = set(updates) - PROFILE_FIELDS
    if unknown:
        raise ValueError("El perfil contiene campos no permitidos.")
    cleaned = {}
    for field, value in updates.items():
        if field in STRING_LIMITS:
            if not isinstance(value, str):
                raise ValueError(f"El campo {field} debe ser texto.")
            value = value.strip()
            if len(value) > STRING_LIMITS[field]:
                raise ValueError(f"El campo {field} es demasiado largo.")
            cleaned[field] = value
        else:
            if value is None:
                cleaned[field] = None
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("La edad debe ser un número.")
            if not math.isfinite(value) or not 0 <= value <= 100:
                raise ValueError("La edad debe estar entre 0 y 100.")
            cleaned[field] = float(value)
    return cleaned


def validate_profile(profile: dict | None = None) -> dict:
    normalized = DEFAULT_PROFILE.copy()
    if profile is not None:
        normalized.update(_validated_updates(profile))
    return normalized


def save_shared_profile(updates: dict, path: Path | None = None) -> tuple[dict, int]:
    cleaned = _validated_updates(updates)
    with closing(_database(path)) as connection:
        row = connection.execute(
            "SELECT profile_json, revision, profile_complete FROM shared_pet_profile WHERE id = 1"
        ).fetchone()
        current = DEFAULT_PROFILE.copy() if row is None else json.loads(row[0])
        revision = 0 if row is None else row[1]
        profile_complete = 0 if row is None else row[2]
        if any(not cleaned[field].strip() for field in ("species", "pet_name") if field in cleaned):
            profile_complete = 0
        if all(current.get(field) == value for field, value in cleaned.items()) and (
            row is None or profile_complete == row[2]
        ):
            connection.commit()
            return current, revision
        current.update(cleaned)
        revision = time.time_ns()
        connection.execute(
            """INSERT OR REPLACE INTO shared_pet_profile
               (id, profile_json, revision, profile_complete)
               VALUES (1, ?, ?, ?)""",
            (json.dumps(current, ensure_ascii=False), revision, profile_complete),
        )
        connection.commit()
    try:
        os.chmod(path or PROFILE_PATH, 0o600)
    except OSError:
        pass
    return current, revision
