import unittest
from ce_labels import label,kind

class DisplayLabels(unittest.TestCase):
 def test_same_record_conjunction_and_illegal_priority(self):
  self.assertEqual(label({'perfectCe':True}), '完美遗物')
  self.assertEqual(label({'darkModifiedCe':True}), '暗改CE')
  self.assertEqual(label({'perfectCe':True,'darkModifiedCe':True}), '完美CE')
  self.assertEqual(label({'perfectCe':True,'darkModifiedCe':True,'illegalCe':True}), '非法CE')
  self.assertEqual(kind(suspected=True), 'ce')
 def test_separate_account_sources_do_not_form_conjunction(self):
  import player_library as book
  row={'ceKinds':['perfect','dark']}
  self.assertNotIn('perfect_dark',book.all_ce_kinds(row))
  self.assertEqual(book.all_ce_kinds(row),['dark','perfect'])
