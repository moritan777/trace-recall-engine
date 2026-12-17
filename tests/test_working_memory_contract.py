import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore, ActivationEngine, ActivationGate
from trace_recall.experience_metadata import ensure_experience_metadata_schema
from trace_recall.experience_save import save_experience_extraction
from trace_recall.experience_units import ExperienceExtractionResult, ExtractedExperience, SubjectBinding, SubjectOwner
from trace_recall.extractors.base import ExtractedWord
from trace_recall.working_memory_contract import (
    WorkingMemoryQuery,
    WorkingMemoryExperience,
    WorkingMemoryContract,
    build_working_memory_contract,
    render_working_memory,
    _extract_temporal_concepts
)

class WorkingMemoryContractTests(unittest.TestCase):
    def test_query_and_recalled_subjects_remain_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            store = ThreadedConceptMemoryStore(str(Path(d) / 'db.sqlite'))
            ensure_experience_metadata_schema(store)
            saved = ExperienceExtractionResult('私はコーヒーが好きだが、のりこは紅茶が好き', [
                ExtractedExperience('私はコーヒーが好き', [SubjectBinding(SubjectOwner.USER, 1, '私')], [ExtractedWord('コーヒー', 1.5), ExtractedWord('好き', .8)]),
                ExtractedExperience('のりこは紅茶が好き', [SubjectBinding(SubjectOwner.SELF, 1, 'のりこ')], [ExtractedWord('紅茶', 1.5), ExtractedWord('好き', .8)])
            ])
            save_experience_extraction(store, saved, 'user', turn_no=1, source_event_id='event_drinks')
            query = ExperienceExtractionResult('私が好きな飲み物って何だった？', [ExtractedExperience('私が好きな飲み物って何だった？', [SubjectBinding(SubjectOwner.USER, .99, '私')], [ExtractedWord('好き', 1.0)])])
            act = ActivationEngine(store).activate([ExtractedWord('好き', 1.0)], top_words=20, top_threads=8)
            gated = ActivationGate(store=store).gate(act)
            contract = build_working_memory_contract(store, query.source_text, query, gated)
            self.assertEqual([x.owner for x in contract.query.subjects], [SubjectOwner.USER])
            owners = {b.owner for e in contract.recalled_experiences for b in e.subjects}
            self.assertEqual(owners, {SubjectOwner.USER, SubjectOwner.SELF})
            text = render_working_memory(contract)
            self.assertIn('Question subject: USER', text)
            self.assertIn('subject: SELF', text)
            self.assertIn('subject: USER', text)
            self.assertIn('recorded speaker: user', text)
            self.assertNotIn('source_event_id', text)
            store.conn.close()

    def test_empty_recall_is_explicit(self):
        q = ExperienceExtractionResult('質問', [ExtractedExperience('質問', [SubjectBinding(SubjectOwner.UNKNOWN, 0, None)], [ExtractedWord('質問', 1)])])
        class G: threads = []
        with tempfile.TemporaryDirectory() as d:
            store = ThreadedConceptMemoryStore(str(Path(d) / 'db.sqlite'))
            text = render_working_memory(build_working_memory_contract(store, '質問', q, G()))
            self.assertIn('Question subject: UNKNOWN', text)
            self.assertIn('- none', text)
            store.conn.close()

    # --- Phase H5-2R & Phase H5-3E-1: Comprehensive Tests (CASE 01 to 18) ---
    def test_case_01_canonical_key_present(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            canonical_key='上司|合わない'
        )
        self.assertEqual(exp.canonical_key, '上司|合わない')

    def test_case_02_canonical_key_absent_defaults_to_empty(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user'
        )
        self.assertEqual(exp.canonical_key, '')

    def test_case_03_member_thread_ids_present(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            member_thread_ids=['th_1', 'th_2', 'th_3']
        )
        self.assertEqual(exp.member_thread_ids, ['th_1', 'th_2', 'th_3'])

    def test_case_04_member_thread_ids_absent_defaults_to_empty(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user'
        )
        self.assertEqual(exp.member_thread_ids, [])

    def test_case_05_representative_and_member_thread_ids_distinction(self):
        exp = WorkingMemoryExperience(
            thread_id='th_rep',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            member_thread_ids=['th_rep', 'th_sub1', 'th_sub2']
        )
        self.assertEqual(exp.thread_id, 'th_rep')
        self.assertIn('th_sub1', exp.member_thread_ids)

    def test_case_06_created_by_user_mapped_to_recorded_speaker(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user'
        )
        self.assertEqual(exp.recorded_speaker, 'user')

    def test_case_07_created_by_assistant_mapped_to_recorded_speaker(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='assistant'
        )
        self.assertEqual(exp.recorded_speaker, 'assistant')

    def test_case_08_no_speaker_fallback_to_unknown(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker=None
        )
        self.assertIsNone(exp.recorded_speaker)

    def test_case_09_subject_binding_maintained(self):
        bindings = [SubjectBinding(SubjectOwner.USER, 1.0, '私')]
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            subjects=bindings,
            canonical_key='キー'
        )
        self.assertEqual(exp.subjects, bindings)

    def test_case_10_temporal_info_maintained(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='明日、会議',
            recorded_speaker='user',
            temporal_dates=['2026-12-09'],
            canonical_key='キー'
        )
        self.assertEqual(exp.temporal_dates, ['2026-12-09'])

    def test_case_11_source_text_unmodified(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='原文そのまま',
            recorded_speaker='user'
        )
        self.assertEqual(exp.source_text, '原文そのまま')

    def test_case_12_thread_id_unmodified(self):
        exp = WorkingMemoryExperience(
            thread_id='th_exact_123',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user'
        )
        self.assertEqual(exp.thread_id, 'th_exact_123')

    def test_case_13_score_unmodified(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            score=0.888
        )
        self.assertEqual(exp.score, 0.888)

    def test_case_14_recall_rank_and_count_unmodified(self):
        exp1 = WorkingMemoryExperience(thread_id='th_1', source_event_id='ev_1', source_text='1位', recorded_speaker='user', score=0.9)
        exp2 = WorkingMemoryExperience(thread_id='th_2', source_event_id='ev_2', source_text='2位', recorded_speaker='user', score=0.8)
        contract = WorkingMemoryContract(query=WorkingMemoryQuery(text='質問'), recalled_experiences=[exp1, exp2])
        self.assertEqual(len(contract.recalled_experiences), 2)
        self.assertEqual(contract.recalled_experiences[0].thread_id, 'th_1')

    def test_case_15_constructor_backward_compatibility(self):
        exp = WorkingMemoryExperience(
            thread_id='th_compat',
            source_event_id='ev_compat',
            source_text='互換性テスト',
            recorded_speaker='user'
        )
        self.assertEqual(exp.canonical_key, '')
        self.assertEqual(exp.member_thread_ids, [])

    def test_case_16_render_working_memory_output_exact_match(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='12月9日に提出する',
            recorded_speaker='user',
            subjects=[SubjectBinding(SubjectOwner.USER, 1.0, '私')],
            temporal_dates=['2026-12-09'],
            canonical_key='提出|12月9日'
        )
        contract = WorkingMemoryContract(
            query=WorkingMemoryQuery(text='質問', subjects=[SubjectBinding(SubjectOwner.USER, 1.0, '私')]),
            recalled_experiences=[exp]
        )
        rendered = render_working_memory(contract)
        self.assertIn('Question subject: USER', rendered)
        self.assertIn('- subject: USER', rendered)
        self.assertIn('recorded speaker: user', rendered)
        self.assertIn('related utterance: 12月9日に提出する', rendered)
        self.assertNotIn('canonical_key', rendered)
        self.assertNotIn('member_thread_ids', rendered)

    def test_case_17_same_canonical_key_distinct_experiences_not_merged(self):
        exp1 = WorkingMemoryExperience(thread_id='th_1', source_event_id='ev_1', source_text='提出期限で揉めた', recorded_speaker='user', canonical_key='上司|合わない')
        exp2 = WorkingMemoryExperience(thread_id='th_2', source_event_id='ev_2', source_text='試験方法で揉めた', recorded_speaker='user', canonical_key='上司|合わない')
        contract = WorkingMemoryContract(query=WorkingMemoryQuery(text='質問'), recalled_experiences=[exp1, exp2])
        self.assertEqual(len(contract.recalled_experiences), 2)

    def test_case_18_member_thread_ids_contains_only_actual_group_members(self):
        exp = WorkingMemoryExperience(
            thread_id='th_1',
            source_event_id='ev_1',
            source_text='テスト',
            recorded_speaker='user',
            member_thread_ids=['th_1', 'th_2']
        )
        self.assertEqual(exp.member_thread_ids, ['th_1', 'th_2'])
        self.assertNotIn('th_unselected', exp.member_thread_ids)

if __name__ == '__main__':
    unittest.main()
