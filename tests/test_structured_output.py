import unittest
import json
from trace_recall.extractors.llm import LLMTraceExtractor
from trace_recall.extractors.schema import EXPERIENCE_EXTRACTION_RESPONSE_FORMAT, EXPERIENCE_EXTRACTION_JSON_SCHEMA
from trace_recall.experience_units import ParticipantContext, SubjectOwner

class TestStructuredOutput(unittest.TestCase):
    def test_schema_definition(self):
        self.assertEqual(EXPERIENCE_EXTRACTION_RESPONSE_FORMAT["type"], "json_schema")
        self.assertEqual(EXPERIENCE_EXTRACTION_RESPONSE_FORMAT["json_schema"]["name"], "experience_extraction")
        props = EXPERIENCE_EXTRACTION_JSON_SCHEMA["properties"]
        self.assertIn("experiences", props)

    def test_extractor_passes_response_format(self):
        captured_kwargs = {}

        def mock_chat_client(**kwargs):
            nonlocal captured_kwargs
            captured_kwargs = kwargs
            return json.dumps({
                "experiences": [
                    {
                        "text": "面接がある",
                        "subjects": [{"owner": "USER", "confidence": 0.95, "evidence": "面接がある"}],
                        "words": [{"word": "面接", "weight": 1.5}]
                    }
                ]
            })

        extractor = LLMTraceExtractor(base_url="http://test/v1", model="test-model", chat_client=mock_chat_client)
        participants = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")
        res = extractor.extract_experiences("面接がある", created_by="user", participants=participants)

        self.assertIn("response_format", captured_kwargs)
        self.assertEqual(captured_kwargs["response_format"], EXPERIENCE_EXTRACTION_RESPONSE_FORMAT)
        self.assertEqual(len(res.experiences), 1)
        self.assertEqual(res.experiences[0].subjects[0].owner, SubjectOwner.USER)

    def test_evidence_rejection_maintained(self):
        def mock_chat_client(**kwargs):
            return json.dumps({
                "experiences": [
                    {
                        "text": "面接がある",
                        "subjects": [{"owner": "USER", "confidence": 0.95, "evidence": "まったく異なる架空のテキスト"}],
                        "words": [{"word": "面接", "weight": 1.5}]
                    }
                ]
            })

        extractor = LLMTraceExtractor(base_url="http://test/v1", model="test-model", chat_client=mock_chat_client)
        participants = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")

        # When evidence is invalid, it falls back to UNKNOWN
        res = extractor.extract_experiences("面接がある", created_by="user", participants=participants)
        self.assertTrue(extractor.last_experience_result_metadata.get("fallback_used"))

if __name__ == "__main__":
    unittest.main()
