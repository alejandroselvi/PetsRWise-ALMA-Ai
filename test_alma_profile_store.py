import tempfile
import unittest
from pathlib import Path

import json
import sqlite3

from alma_profile_store import (
    is_shared_profile_complete,
    load_shared_profile,
    mark_shared_profile_complete,
    save_shared_profile,
    validate_profile,
)


class SharedPetProfileTest(unittest.TestCase):
    def test_profile_defaults_and_partial_updates_are_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            original, revision = load_shared_profile(path)
            self.assertEqual(original["pet_name"], "Max")
            self.assertEqual(revision, 0)
            self.assertFalse(is_shared_profile_complete(path))

            updated, new_revision = save_shared_profile(
                {"species": "Gato", "pet_name": "Luna"}, path
            )
            reloaded, stored_revision = load_shared_profile(path)

            self.assertGreater(new_revision, revision)
            self.assertEqual(updated["breed"], original["breed"])
            self.assertEqual(reloaded["species"], "Gato")
            self.assertEqual(reloaded["pet_name"], "Luna")
            self.assertEqual(stored_revision, new_revision)
            self.assertFalse(is_shared_profile_complete(path))
            mark_shared_profile_complete(path)
            self.assertTrue(is_shared_profile_complete(path))

            save_shared_profile({"age": None}, path)
            self.assertIsNone(load_shared_profile(path)[0]["age"])

    def test_completion_requires_species_and_name_and_clearing_either_locks_again(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            save_shared_profile({"species": "", "pet_name": "Luna"}, path)
            with self.assertRaises(ValueError):
                mark_shared_profile_complete(path)

            save_shared_profile({"species": "Gato", "pet_name": "Luna"}, path)
            mark_shared_profile_complete(path)
            save_shared_profile({"pet_name": ""}, path)
            self.assertFalse(is_shared_profile_complete(path))

    def test_confirming_default_species_and_name_can_complete_without_other_answers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            mark_shared_profile_complete(path)
            self.assertTrue(is_shared_profile_complete(path))

    def test_legacy_custom_basics_are_migrated_as_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            with sqlite3.connect(path) as connection:
                connection.execute(
                    """CREATE TABLE shared_pet_profile (
                        id INTEGER PRIMARY KEY,
                        profile_json TEXT NOT NULL,
                        revision INTEGER NOT NULL
                    )"""
                )
                connection.execute(
                    "INSERT INTO shared_pet_profile VALUES (1, ?, 1)",
                    (json.dumps({
                        "species": "Gato", "pet_name": "Luna",
                        "breed": "Criolla", "age": 2.0, "sex": "Hembra",
                    }),),
                )
            self.assertTrue(is_shared_profile_complete(path))

    def test_legacy_placeholder_profile_requires_onboarding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            with sqlite3.connect(path) as connection:
                connection.execute(
                    """CREATE TABLE shared_pet_profile (
                        id INTEGER PRIMARY KEY,
                        profile_json TEXT NOT NULL,
                        revision INTEGER NOT NULL
                    )"""
                )
                connection.execute(
                    "INSERT INTO shared_pet_profile VALUES (1, ?, 1)",
                    (json.dumps({
                        "species": "Perro", "pet_name": "Max",
                        "breed": "Criollo / Mestizo", "age": 3.0, "sex": "Hembra",
                    }),),
                )
            self.assertFalse(is_shared_profile_complete(path))

    def test_profile_rejects_unknown_fields_and_invalid_ages(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sqlite3"
            with self.assertRaises(ValueError):
                save_shared_profile({"location": "Miami"}, path)
            with self.assertRaises(ValueError):
                save_shared_profile({"age": float("nan")}, path)

    def test_validate_profile_normalizes_browser_scoped_profile_without_persisting(self):
        profile = validate_profile({"species": "Gato", "pet_name": "Luna"})
        self.assertEqual(profile["species"], "Gato")
        self.assertEqual(profile["pet_name"], "Luna")
        self.assertEqual(profile["breed"], "Criollo / Mestizo")
        with self.assertRaises(ValueError):
            validate_profile({"location": "Miami"})


if __name__ == "__main__":
    unittest.main()
