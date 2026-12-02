import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trace_recall.experience_units import ParticipantContext, SubjectOwner  # noqa: E402
from trace_recall.extractors.llm import LLMTraceExtractor  # noqa: E402


def response(experiences):
    return json.dumps({"experiences": experiences}, ensure_ascii=False)


class ExperienceExtractorShadowTests(unittest.TestCase):
    def make_extractor(self, payload):
        calls = []

        def client(**kwargs):
            calls.append(kwargs)
            return payload

        return LLMTraceExtractor(
            base_url="http://example.test/v1",
            model="test-model",
            chat_client=client,
        ), calls

    def test_participant_display_names_are_sent_as_identity_hints(self):
        extractor, calls = self.make_extractor(response([{
            "text": "みつきはチーズケーキが好き",
            "subjects": [{"owner": "USER", "confidence": 0.97, "evidence": "みつき"}],
            "words": [{"word": "チーズケーキ", "weight": 1.4}],
        }]))
        extractor.extract_experiences(
            "みつきはチーズケーキが好き",
            created_by="assistant",
            participants=ParticipantContext(self_display_name="のりこ", user_display_name="みつき"),
        )
        payload = calls[0]["messages"][1]["content"]
        self.assertIn('"SELF": "のりこ"', payload)
        self.assertIn('"USER": "みつき"', payload)

    def test_splits_one_sentence_when_subject_changes(self):
        extractor, calls = self.make_extractor(response([
            {
                "text": "私はコーヒーが好き",
                "subjects": [{"owner": "USER", "confidence": 0.98, "evidence": "私はコーヒーが好き"}],
                "words": [{"word": "コーヒー", "weight": 1.4}, {"word": "好き", "weight": 1.1}],
            },
            {
                "text": "のりこは紅茶が好き",
                "subjects": [{"owner": "SELF", "confidence": 0.98, "evidence": "のりこは紅茶が好き"}],
                "words": [{"word": "紅茶", "weight": 1.4}, {"word": "好き", "weight": 1.1}],
            },
        ]))
        result = extractor.extract_experiences(
            "私はコーヒーが好きだが、のりこは紅茶が好き",
            created_by="user",
            assistant_name="のりこ",
        )
        self.assertEqual(len(result.experiences), 2)
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.USER)
        self.assertEqual(result.experiences[1].subjects[0].owner, SubjectOwner.SELF)
        self.assertEqual(len(calls), 1)

    def test_keeps_multiple_sentences_as_one_related_experience(self):
        text = "来週奥多摩へキャンプに行く予定。久しぶりだから楽しみ。"
        extractor, _ = self.make_extractor(response([
            {
                "text": text,
                "subjects": [{"owner": "USER", "confidence": 0.96, "evidence": text}],
                "words": [{"word": "奥多摩", "weight": 1.3}, {"word": "キャンプ", "weight": 1.4}],
            }
        ]))
        result = extractor.extract_experiences(text, created_by="user", assistant_name="のりこ")
        self.assertEqual(len(result.experiences), 1)

    def test_supports_multiple_subjects_in_one_unit(self):
        text = "私とのりこは、それぞれ違う映画が好き"
        extractor, _ = self.make_extractor(response([
            {
                "text": text,
                "subjects": [
                    {"owner": "USER", "confidence": 0.9, "evidence": "私"},
                    {"owner": "SELF", "confidence": 0.9, "evidence": "のりこ"},
                ],
                "words": [{"word": "映画", "weight": 1.3}, {"word": "好き", "weight": 1.0}],
            }
        ]))
        result = extractor.extract_experiences(text, created_by="user", assistant_name="のりこ")
        self.assertEqual(
            [item.owner for item in result.experiences[0].subjects],
            [SubjectOwner.USER, SubjectOwner.SELF],
        )

    def test_shared_prompt_does_not_equate_cooccurrence_with_shared_experience(self):
        extractor, calls = self.make_extractor(response([{
            "text": "私とのりこは違う映画が好き",
            "subjects": [
                {"owner": "USER", "confidence": 0.99, "evidence": "私"},
                {"owner": "SELF", "confidence": 0.99, "evidence": "のりこ"},
            ],
            "words": [{"word": "映画", "weight": 1.2}],
        }]))
        extractor.extract_experiences(
            "私とのりこは違う映画が好き",
            created_by="user",
            participants=ParticipantContext(self_display_name="のりこ", user_display_name="雅行"),
        )
        prompt = calls[0]["messages"][0]["content"]
        self.assertIn("Do not add SHARED merely because both USER and SELF appear", prompt)

    def test_prompt_distinguishes_subject_from_object_and_anonymous_third_party(self):
        extractor, calls = self.make_extractor(response([{
            "text": "私は月なら地球を眺めたいな",
            "subjects": [{"owner": "SELF", "confidence": 0.99, "evidence": "私は"}],
            "words": [{"word": "地球", "weight": 1.2}],
        }]))
        extractor.extract_experiences("私は月なら地球を眺めたいな", created_by="assistant", participants=ParticipantContext(self_display_name="のりこ", user_display_name="雅行"))
        prompt = calls[0]["messages"][0]["content"]
        self.assertIn("Mere objects, places, destinations, or things being observed are not THIRD_PARTY subjects", prompt)
        self.assertIn("A third party may be anonymous", prompt)

    def test_prompt_splits_independent_subject_facts_but_preserves_relations(self):
        extractor, calls = self.make_extractor(response([{
            "text": "私はコーヒーが好き",
            "subjects": [{"owner": "USER", "confidence": 0.99, "evidence": "私は"}],
            "words": [{"word": "コーヒー", "weight": 1.3}],
        }]))
        extractor.extract_experiences("私はコーヒーが好きだが、のりこは紅茶が好き", created_by="user", participants=ParticipantContext(self_display_name="のりこ", user_display_name="雅行"))
        prompt = calls[0]["messages"][0]["content"]
        self.assertIn("Multiple subject bindings do not by themselves justify merging independent facts", prompt)

    def test_shared_supports_joint_imagined_world(self):
        text = "青雷ツバメで二人で月へ行ったら地球を眺めよう"
        extractor, _ = self.make_extractor(response([
            {
                "text": text,
                "subjects": [{"owner": "SHARED", "confidence": 0.95, "evidence": "二人で月へ行ったら"}],
                "words": [{"word": "青雷ツバメ", "weight": 1.4}, {"word": "月", "weight": 1.2}],
            }
        ]))
        result = extractor.extract_experiences(text, created_by="user", assistant_name="のりこ")
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.SHARED)

    def test_quote_can_bind_to_third_party(self):
        text = "田中さんが『私はコーヒーが好き』と言っていた"
        extractor, _ = self.make_extractor(response([
            {
                "text": text,
                "subjects": [{"owner": "THIRD_PARTY", "confidence": 0.97, "evidence": "田中さん"}],
                "words": [{"word": "田中さん", "weight": 1.3}, {"word": "コーヒー", "weight": 1.2}],
            }
        ]))
        result = extractor.extract_experiences(text, created_by="user", assistant_name="のりこ")
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.THIRD_PARTY)

    def test_assistant_first_person_can_be_self(self):
        text = "私は月なら地球を眺めたいな"
        extractor, _ = self.make_extractor(response([
            {
                "text": text,
                "subjects": [{"owner": "SELF", "confidence": 0.96, "evidence": "私は"}],
                "words": [{"word": "月", "weight": 1.3}, {"word": "地球", "weight": 1.2}],
            }
        ]))
        result = extractor.extract_experiences(text, created_by="assistant", assistant_name="のりこ")
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.SELF)

    def test_invalid_or_failed_llm_returns_one_unknown_unit(self):
        def failing_client(**kwargs):
            raise RuntimeError("offline")

        extractor = LLMTraceExtractor(
            base_url="http://example.test/v1",
            model="test-model",
            chat_client=failing_client,
        )
        result = extractor.extract_experiences("前に好きって言ってたよね", created_by="user")
        self.assertEqual(len(result.experiences), 1)
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.UNKNOWN)
        self.assertTrue(extractor.last_experience_result_metadata["fallback_used"])

    def test_rejects_more_than_four_units_and_falls_back_unknown(self):
        rows = [
            {
                "text": f"経験{i}",
                "subjects": [{"owner": "UNKNOWN", "confidence": 0.0}],
                "words": [{"word": f"経験{i}", "weight": 1.0}],
            }
            for i in range(5)
        ]
        extractor, _ = self.make_extractor(response(rows))
        result = extractor.extract_experiences("長い発話", created_by="user")
        self.assertEqual(len(result.experiences), 1)
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.UNKNOWN)
        self.assertTrue(extractor.last_experience_result_metadata["fallback_used"])

    def test_existing_extract_contract_is_unchanged(self):
        extractor = LLMTraceExtractor(
            base_url="http://example.test/v1",
            model="test-model",
            chat_client=lambda **kwargs: json.dumps({"words": [{"word": "映画", "weight": 1.4}]}),
        )
        words = extractor.extract("映画")
        self.assertEqual([(item.word, item.weight) for item in words], [("映画", 1.4)])


if __name__ == "__main__":
    unittest.main()
