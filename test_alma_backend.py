"""Offline smoke tests. No API request is performed."""
import os
import unittest
from unittest.mock import Mock

from alma_backend import (
    AlmaProfile, ask_alma, build_tools, extract_sources, instructions_for,
    possible_emergency, vector_ids_from_env,
)
from alma_voice import DEFAULT_SPEED, speech_instructions


class AlmaBackendTests(unittest.TestCase):
    def test_single_vector_backward_compatible(self):
        self.assertEqual(vector_ids_from_env({'ALMA_VECTOR_STORE_ID': 'vs_one'}), ['vs_one'])

    def test_multiple_vector_ids(self):
        self.assertEqual(vector_ids_from_env({'ALMA_VECTOR_STORE_IDS': 'vs_one, vs_two, vs_one'}),
                         ['vs_one', 'vs_two'])

    def test_no_placeholder_ids(self):
        self.assertEqual(vector_ids_from_env({'ALMA_VECTOR_STORE_IDS': 'x, no, vs_'}), [])

    def test_tools_include_file_and_web(self):
        tools = build_tools(['vs_one', 'vs_two'], True)
        self.assertEqual(tools[0]['vector_store_ids'], ['vs_one', 'vs_two'])
        self.assertEqual(tools[1]['type'], 'web_search')

    def test_tools_allow_web_off(self):
        self.assertEqual(len(build_tools(['vs_one'], False)), 1)

    def test_evidence_extraction(self):
        response = {'output': [
            {'type': 'file_search_call', 'results': [{'filename': 'intake_es_v1.md'}]},
            {'type': 'message', 'content': [{'annotations': [
                {'type': 'url_citation', 'title': 'Demo vet website', 'url': 'https://example.com/vet'}
            ]}]}
        ]}
        sources = extract_sources(response)
        self.assertEqual(len(sources), 2)
        self.assertEqual(sources[0]['title'], 'intake_es_v1.md')
        self.assertEqual(sources[1]['url'], 'https://example.com/vet')

    def test_potential_emergency_phrase(self):
        self.assertTrue(possible_emergency('Mi gato no puede orinar'))
        self.assertFalse(possible_emergency('Hola, tengo un perro'))

    def test_api_call_uses_store_and_state(self):
        response = Mock(output_text='Demo', id='resp_test', output=[])
        client = Mock()
        client.responses.create.return_value = response
        out = ask_alma(client, 'Hola ALMA', AlmaProfile(), ['vs_one'],
                       previous_response_id='resp_previous', use_web_search=True, model='test-model')
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs['previous_response_id'], 'resp_previous')
        self.assertEqual(kwargs['model'], 'test-model')
        self.assertEqual(kwargs['tools'][0]['vector_store_ids'], ['vs_one'])
        self.assertEqual(out.text, 'Demo')

    def test_unknown_pet_age_is_not_presented_as_zero_years(self):
        instructions = instructions_for(AlmaProfile(age=None))
        self.assertIn('Pet age in years: not provided', instructions)

    def test_petsrwise_facts_require_configured_source(self):
        instructions = ' '.join(instructions_for(AlmaProfile()).split())
        self.assertIn('For factual questions about PetsRWise itself', instructions)
        self.assertIn('ALWAYS consult the configured vector stores with file_search', instructions)
        self.assertIn('do not guess, fill gaps, or claim a feature or partnership', instructions)

    def test_first_response_introduces_alma_as_petsrwise_virtual_assistant(self):
        instructions = ' '.join(instructions_for(AlmaProfile()).split())
        self.assertIn('On the first assistant response in a new conversation', instructions)
        self.assertIn("Pets R Wise's virtual assistant for general veterinary guidance", instructions)
        self.assertIn('do not repeat the introduction in later turns', instructions)

    def test_emergency_referral_skips_api_and_tools(self):
        prompts = ["Tiene dificultad para respirar", "Se desplomó", "Tiene convulsiones",
                   "No puede orinar", "Fue atropellado", "Comió veneno",
                   "Possible toxic ingestion", "She is unconscious", "He was hit by a car"]
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                client = Mock()
                reply = ask_alma(client, prompt, AlmaProfile(), ['vs_one'])
                client.responses.create.assert_not_called()
                self.assertIn('ahora mismo', reply.text)
                self.assertIsNotNone(reply.warning)
                self.assertIsNone(reply.response_id)

    def test_emergency_normalization_and_english(self):
        client = Mock()
        reply = ask_alma(client, 'COMIO   VENENO', AlmaProfile(language='English'), [])
        self.assertIn('Seek emergency veterinary care now', reply.text)
        client.responses.create.assert_not_called()

    def test_voice_locale_configuration(self):
        self.assertEqual(DEFAULT_SPEED, 1.2)
        self.assertIn('latinoamericano', speech_instructions('Español'))
        self.assertIn('United States English', speech_instructions('English'))

if __name__ == '__main__':
    unittest.main()
