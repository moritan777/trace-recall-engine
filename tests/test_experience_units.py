import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trace_recall.experience_units import (  # noqa: E402
    MAX_EXPERIENCE_UNITS_PER_SOURCE,
    ExperienceExtractionResult,
    ParticipantContext,
    ExtractedExperience,
    SubjectBinding,
    SubjectOwner,
)
from trace_recall.extractors.base import ExtractedWord  # noqa: E402


class SubjectBindingModelTests(unittest.TestCase):
    def test_subject_owner_contract_is_complete(self):
        self.assertEqual(
            [owner.value for owner in SubjectOwner],
            ["SELF", "USER", "SHARED", "THIRD_PARTY", "UNKNOWN"],
        )

    def test_participant_context_accepts_optional_display_names(self):
        value = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")
        self.assertEqual(value.self_display_name, "のりこ")
        self.assertEqual(value.user_display_name, "みつき")

    def test_participant_context_rejects_blank_display_name(self):
        with self.assertRaises(ValueError):
            ParticipantContext(user_display_name="   ")

    def test_subject_binding_accepts_verbatim_evidence(self):
        binding = SubjectBinding(
            owner=SubjectOwner.USER,
            confidence=0.98,
            evidence="私はコーヒーが好き",
        )
        self.assertEqual(binding.owner, SubjectOwner.USER)
        self.assertEqual(binding.evidence, "私はコーヒーが好き")

    def test_subject_binding_rejects_out_of_range_confidence(self):
        with self.assertRaises(ValueError):
            SubjectBinding(owner=SubjectOwner.UNKNOWN, confidence=1.01)

    def test_experience_requires_subjects_and_words(self):
        word = ExtractedWord("コーヒー", 1.4)
        binding = SubjectBinding(SubjectOwner.USER, 0.98, "私はコーヒーが好き")
        with self.assertRaises(ValueError):
            ExtractedExperience("私はコーヒーが好き", [], [word])
        with self.assertRaises(ValueError):
            ExtractedExperience("私はコーヒーが好き", [binding], [])

    def test_one_source_can_contain_two_subject_specific_experiences(self):
        source = "私はコーヒーが好きだが、のりこは紅茶が好き"
        result = ExperienceExtractionResult(
            source_text=source,
            experiences=[
                ExtractedExperience(
                    text="私はコーヒーが好き",
                    subjects=[SubjectBinding(SubjectOwner.USER, 0.98, "私はコーヒーが好き")],
                    words=[ExtractedWord("コーヒー", 1.4), ExtractedWord("好き", 1.1)],
                ),
                ExtractedExperience(
                    text="のりこは紅茶が好き",
                    subjects=[SubjectBinding(SubjectOwner.SELF, 0.98, "のりこは紅茶が好き")],
                    words=[ExtractedWord("紅茶", 1.4), ExtractedWord("好き", 1.1)],
                ),
            ],
        )
        self.assertEqual(len(result.experiences), 2)
        self.assertEqual(result.experiences[0].subjects[0].owner, SubjectOwner.USER)
        self.assertEqual(result.experiences[1].subjects[0].owner, SubjectOwner.SELF)

    def test_multiple_sentences_can_remain_one_experience(self):
        text = "来週奥多摩へキャンプに行く予定。久しぶりだから楽しみ。"
        result = ExperienceExtractionResult(
            source_text=text,
            experiences=[
                ExtractedExperience(
                    text=text,
                    subjects=[SubjectBinding(SubjectOwner.USER, 0.95, text)],
                    words=[ExtractedWord("奥多摩", 1.3), ExtractedWord("キャンプ", 1.4)],
                )
            ],
        )
        self.assertEqual(len(result.experiences), 1)

    def test_result_rejects_more_than_four_experiences(self):
        experience = ExtractedExperience(
            text="経験",
            subjects=[SubjectBinding(SubjectOwner.UNKNOWN, 0.0)],
            words=[ExtractedWord("経験", 1.0)],
        )
        with self.assertRaises(ValueError):
            ExperienceExtractionResult("元発話", [experience] * (MAX_EXPERIENCE_UNITS_PER_SOURCE + 1))


if __name__ == "__main__":
    unittest.main()
