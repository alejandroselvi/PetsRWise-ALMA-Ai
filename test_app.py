import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class OptionalProfileHomeTest(unittest.TestCase):
    def test_incomplete_profile_does_not_block_chat_or_quick_actions(self):
        with tempfile.TemporaryDirectory() as directory:
            profile_path = Path(directory) / "profile.sqlite3"
            with patch("alma_profile_store.PROFILE_PATH", profile_path):
                app = AppTest.from_file("app.py", default_timeout=20).run()

        self.assertEqual(list(app.exception), [])
        buttons = {button.label for button in app.button}
        self.assertTrue({
            "Tiene síntomas",
            "Quiero saber si es urgente",
            "Buscar clínica",
            "Solo necesito orientación",
        }.issubset(buttons))
        self.assertIn("📝 Completar perfil paso a paso", buttons)
        self.assertFalse(any("Antes de empezar" in item.value for item in app.subheader))
        self.assertFalse(any("Pregunta " in item.value for item in app.caption))


if __name__ == "__main__":
    unittest.main()
