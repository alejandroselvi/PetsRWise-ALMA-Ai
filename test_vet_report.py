import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from vet_report import (
    build_vet_report_pdf,
    summarize_owner_messages,
    vet_report_filename,
)


class VetReportTests(unittest.TestCase):
    def test_summary_uses_only_user_messages_and_requests_non_diagnostic_notes(self):
        client = Mock()
        client.responses.create.return_value.output_text = (
            "Motivo de consulta: Vómitos.\nSíntomas y cambios observados: No informado."
        )
        messages = [
            {"role": "user", "content": "Mi perro vomitó dos veces."},
            {"role": "assistant", "content": "Administra este tratamiento."},
            {"role": "user", "content": "Empezó esta mañana."},
        ]

        result = summarize_owner_messages(client, messages, "Español", "test-model")

        request = client.responses.create.call_args.kwargs
        self.assertIn("Mi perro vomitó dos veces", request["input"])
        self.assertIn("Empezó esta mañana", request["input"])
        self.assertNotIn("Administra este tratamiento", request["input"])
        self.assertIn("no diagnostiques", request["instructions"])
        self.assertIn("No informado", result)

    def test_summary_requires_at_least_one_owner_message(self):
        client = Mock()
        with self.assertRaises(ValueError):
            summarize_owner_messages(
                client, [{"role": "assistant", "content": "Hola"}], "Español", "test-model"
            )
        client.responses.create.assert_not_called()

    def test_pdf_builds_with_unknown_profile_fields_and_unicode(self):
        pdf = build_vet_report_pdf(
            {"pet_name": "Luna 🐶", "species": "", "breed": "", "age": None, "sex": ""},
            "Motivo de consulta: No informado.\nPreguntas: ¿Qué debo consultar?",
            "Español",
        )

        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/Subtype /Image", pdf)

    def test_download_filename_is_safe_and_dated(self):
        generated_at = datetime(2026, 12, 14, tzinfo=timezone.utc)
        self.assertEqual(
            vet_report_filename("Mía & Luna", generated_at),
            "reporte-veterinario-mia-luna-2026-12-14.pdf",
        )


if __name__ == "__main__":
    unittest.main()
