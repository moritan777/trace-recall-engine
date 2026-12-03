import json, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FIXTURES=json.loads((ROOT/'tests'/'fixtures'/'experience_semantics.json').read_text(encoding='utf-8'))
VALID={'SELF','USER','SHARED','THIRD_PARTY','UNKNOWN'}
class ExperienceSemanticsFixtureTests(unittest.TestCase):
 def test_fixture_contract(self):
  self.assertEqual(len({r['id'] for r in FIXTURES}),len(FIXTURES))
  for r in FIXTURES:
   self.assertIn(r['speaker'],{'user','assistant'}); self.assertTrue(1<=r['expected_units']<=4); self.assertEqual(r['expected_units'],len(r['expected_subjects']))
   self.assertTrue(r['participants']['self']); self.assertTrue(r['participants']['user'])
   for owners in r['expected_subjects']: self.assertTrue(owners and set(owners)<=VALID)
 def test_required_semantic_categories_are_represented(self):
  seen={o for r in FIXTURES for group in r['expected_subjects'] for o in group}
  self.assertEqual(seen,VALID)
 def test_contract_contains_split_merge_and_multi_subject_cases(self):
  by_id={r['id']:r for r in FIXTURES}
  self.assertEqual(by_id['split_user_self']['expected_units'],2)
  self.assertEqual(by_id['multisentence_same_preference']['expected_units'],1)
  self.assertEqual(by_id['multiple_subjects_one_unit']['expected_subjects'],[['USER','SELF']])
if __name__=='__main__': unittest.main()
