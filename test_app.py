import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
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
        self.assertNotIn("📄 Preparar reporte para el veterinario", buttons)
        hero_html = "\n".join(item.value for item in app.markdown)
        self.assertIn("Foto ilustrativa de ALMA", hero_html)
        self.assertIn("Robot asistente de ALMA", hero_html)
        self.assertIn("Tu asistente veterinaria con IA", hero_html)
        with Image.open(Path("assets/alma_portrait_cutout.png")) as alma_photo:
            self.assertEqual(alma_photo.mode, "RGBA")
            self.assertEqual(alma_photo.getpixel((0, 0))[3], 0)
        self.assertNotIn("Un perro y un gato", hero_html)
        self.assertNotIn("prw-hero-features", hero_html)
        self.assertNotIn("Preguntas de salud", hero_html)
        self.assertFalse(any("Antes de empezar" in item.value for item in app.subheader))
        self.assertFalse(any("Pregunta " in item.value for item in app.caption))

    def test_vet_report_download_requires_review_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            profile_path = Path(directory) / "profile.sqlite3"
            with patch("alma_profile_store.PROFILE_PATH", profile_path), \
                 patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}), \
                 patch(
                     "vet_report.summarize_owner_messages",
                     return_value="Motivo de consulta: No informado.",
                 ):
                app = AppTest.from_file("app.py", default_timeout=20).run()
                app.session_state["messages"] = [
                    {"role": "user", "content": "Mi perro no quiere comer."}
                ]
                app.run()
                app.button(key="prepare_vet_report").click().run()

                self.assertEqual(len(app.get("download_button")), 0)
                next(
                    item for item in app.checkbox if item.key == "vet_report_confirmed"
                ).set_value(True).run()
                self.assertEqual(len(app.get("download_button")), 1)


if __name__ == "__main__":
    unittest.main()
