import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import ce_marking,ce_tags,ce_library,ce_labels


class MarkingSwitches(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.location=Path(self.temp.name)/'ce-marking.json'
  self.env=patch.dict(os.environ,{'NIGHTREIGN_CE_MARKING':str(self.location)});self.env.start()
 def tearDown(self):self.env.stop();self.temp.cleanup()
 def test_defaults_partial_updates_and_reload_share_one_file(self):
  self.assertTrue(all(ce_marking.flags().values()))
  ce_marking.update({'illegal':False});ce_marking.update({'dark':False})
  ce_marking._cache.clear();flags=ce_marking.flags()
  self.assertFalse(flags['illegal']);self.assertFalse(flags['dark']);self.assertTrue(flags['perfect'])
  self.assertEqual(json.loads(self.location.read_text())['flags'],flags)
  with self.assertRaises(ValueError):ce_marking.update({'illegal':'false'})
 def test_illegal_and_dark_are_independent_and_do_not_reclassify(self):
  raw={'illegalCe':True,'visibleIllegalCe':True,'darkModifiedCe':False}
  ce_marking.update({'illegal':False})
  self.assertFalse(ce_marking.audit_flags(raw)['illegalCe'])
  raw['darkModifiedCe']=True
  self.assertTrue(ce_marking.audit_flags(raw)['darkModifiedCe'])
  ce_marking.update({'illegal':True,'dark':False})
  self.assertTrue(ce_marking.audit_flags(raw)['visibleIllegalCe'])
  self.assertFalse(ce_marking.audit_flags(raw)['darkModifiedCe'])
 def test_disabling_auto_keeps_human_labels_and_snapshot(self):
  ce_marking.update({'perfect':False,'suspected':False})
  initial={'perfect':True,'suspected':False}
  self.assertFalse(ce_labels.resolve_tags(initial)['perfect']);self.assertTrue(initial['perfect'])
  self.assertTrue(ce_labels.resolve_tags(initial,{'ce_status':'ce','perfect_ce':1,'ce_manual':1})['perfect'])
  self.assertTrue(ce_labels.resolve_tags({'manualOverride':True},{'ce_status':'ce','perfect_ce':0})['suspected'])
  ce_marking.update({'perfect':True});self.assertTrue(ce_labels.resolve_tags(initial)['perfect'])
 def test_verdict_keeps_raw_candidates_but_does_not_automatically_mark(self):
  ce_marking.update({'perfect':False,'suspected':False,'dark':False})
  effective=dict(perfect=True,suspected=False,nonOfficialCount=1,complete=True,reason='test')
  with patch('effective_rules.evaluate',return_value=effective):
   verdict=ce_library.evaluate({},audit={'illegalCe':True,'visibleIllegalCe':False,'darkModifiedCe':True},current={'settings':{},'revision':1})
  self.assertFalse(verdict['ce']);self.assertFalse(verdict['automaticPerfectCe']);self.assertTrue(verdict['rawAutomaticPerfectCe'])
 def test_automatic_style_off_does_not_disable_explicit_preview(self):
  import style_classifier
  ce_marking.update({'styles':False})
  with patch.object(style_classifier,'classify_record',return_value={'tags':['test'],'evidence':[],'version':'test'}) as classify:
   row={'tags':['human']};style_classifier.identify_new_record(row)
   self.assertEqual(row['baseTags'],[]);self.assertEqual(row['tags'],['human']);classify.assert_not_called()
   self.assertEqual(style_classifier.classify_record({})['tags'],['test'])
 def test_saved_automatic_ce_status_does_not_become_manual_suspected(self):
  initial={'perfect':False,'suspected':False}
  self.assertFalse(ce_labels.resolve_tags(initial,{'ce_status':'ce','perfect_ce':0,'ce_manual':0})['suspected'])
 def test_record_warning_projection_keeps_manual_perfect(self):
  ce_marking.update({'dark':False,'perfect':False,'illegal':False})
  self.assertEqual(ce_marking.filter_kind('perfect_dark'),'')
  self.assertEqual(ce_marking.filter_kind('perfect_dark',manual=True),'perfect')
  self.assertEqual(ce_marking.filter_kind('illegal'),'')


if __name__=='__main__':unittest.main()
