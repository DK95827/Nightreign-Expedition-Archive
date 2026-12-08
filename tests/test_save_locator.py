import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from save_locator import discover,parse_vdf,steam_accounts,STEAM_BASE

A='76561198000000002';B='76561198000000001'
class SaveDiscovery(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def save(self,sid,name='NR0000.sl2.bak'):
  p=self.base/'Nightreign'/sid/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'test');return str(p)
 def find(self,preferred='',active='',accounts=None):
  return discover(preferred,self.base,active,accounts or [])
 def test_active_account_wins_over_copied_path_and_sort_order(self):
  other=self.save(B);own=self.save(A)
  self.assertEqual(self.find(other,A)['path'],own)
 def test_main_save_without_backup(self):
  own=self.save(A,'NR0000.sl2');self.assertEqual(self.find(active=A)['path'],own)
 def test_main_preferred_over_backup(self):
  own=self.save(A,'NR0000.sl2');self.save(A);self.assertEqual(self.find(active=A)['path'],own)
 def test_active_account_without_save_does_not_use_others(self):
  self.save(B);r=self.find(active=A);self.assertEqual(Path(r['path']).parent.name,A);self.assertFalse(Path(r['path']).exists())
 def test_unique_recent_account(self):
  self.save(B);own=self.save(A)
  self.assertEqual(self.find(accounts=[{'steamId':A,'name':'中文昵称','recent':True}])['path'],own)
 def test_ambiguous_accounts_require_selection(self):
  self.save(A);self.save(B);r=self.find();self.assertEqual(r['source'],'choose');self.assertEqual(r['path'],'');self.assertEqual(len(r['candidates']),2)
 def test_single_save_without_steam_registry(self):
  own=self.save(A);self.assertEqual(self.find()['path'],own)
 def test_local_preference_without_active_steam(self):
  self.save(B);own=self.save(A);self.assertEqual(self.find(own)['path'],own)
 def test_foreign_preference_is_ignored(self):
  foreign=self.base/'foreign.sl2';foreign.write_bytes(b'x');own=self.save(A);self.assertEqual(self.find(str(foreign))['path'],own)
 def test_no_saves_has_no_hardcoded_account(self):
  self.assertEqual(self.find()['path'],'')
 def test_vdf_accounts_unicode_empty_values_comments_and_registry(self):
  install=self.base/'Steam';(install/'config').mkdir(parents=True)
  text='// header\n"users" { "'+A+'" { "AccountName" "login" "PersonaName" "" "MostRecent" "1" } "'+B+'" { "PersonaName" "中文昵称" "MostRecent" "0" } }'
  (install/'config/loginusers.vdf').write_text(text,'utf8')
  def registry(key,name):return {'SteamPath':str(install),'ActiveUser':int(A)-STEAM_BASE}.get(name)
  with patch('save_locator._registry',side_effect=registry):active,rows=steam_accounts()
  self.assertEqual(active,A);self.assertEqual(rows[0]['name'],'login');self.assertTrue(rows[0]['recent']);self.assertEqual(rows[1]['name'],'中文昵称')
 def test_missing_registry_and_invalid_active_value(self):
  with patch('save_locator._registry',return_value=None):self.assertEqual(steam_accounts(),('',[]))
 def test_game_start_rechecks_account_and_updates_shared_backend(self):
  import queue
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  old=self.save(B);own=self.save(A)
  backend=Mock();backend.request.return_value={'savePath':own,'libraries':[]}
  app=SimpleNamespace(target_path=old,backend=backend,events=queue.Queue())
  with patch('assistant.discover',return_value={'path':own}):Assistant.auto_select_save(app)
  backend.request.assert_called_once_with('/api/sync-config',{'savePath':own})
  kind,value=app.events.get_nowait();self.assertEqual(kind,'backend_config');self.assertEqual(value['config']['savePath'],own)
 def test_missing_account_save_does_not_write_unusable_path(self):
  import queue
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  app=SimpleNamespace(target_path='',backend=Mock(),events=queue.Queue())
  with patch('assistant.discover',return_value={'path':str(self.base/'missing.sl2')}):Assistant.auto_select_save(app)
  app.backend.request.assert_not_called()
 def test_account_change_triggers_switch_even_without_running_game(self):
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  app=SimpleNamespace(_detected_steam_account=A,auto_select_save=Mock(),events=Mock())
  with patch('assistant.active_account',return_value=B):
   Assistant.check_steam_account(app);Assistant.check_steam_account(app)
  app.auto_select_save.assert_called_once_with(allow_missing=True)
  self.assertEqual(app._detected_steam_account,B)
 def test_logout_does_not_select_a_random_account(self):
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  app=SimpleNamespace(_detected_steam_account=A,auto_select_save=Mock(),events=Mock())
  with patch('assistant.active_account',return_value=''):Assistant.check_steam_account(app)
  app.auto_select_save.assert_not_called();self.assertEqual(app._detected_steam_account,A)
 def test_manual_mode_ignores_steam_account_switch(self):
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  app=SimpleNamespace(_detected_steam_account=A,auto_switch_save=False,auto_select_save=Mock(),events=Mock())
  with patch('assistant.active_account',return_value=B):Assistant.check_steam_account(app)
  app.auto_select_save.assert_not_called()
  app.events.put.assert_called_once_with(('save_account_identity',None))
 def test_switch_to_account_without_save_clears_old_sync_then_recovers(self):
  import queue
  from types import SimpleNamespace
  from unittest.mock import Mock
  from assistant import Assistant
  old=self.save(A);future=self.base/'Nightreign'/B/'NR0000.sl2.bak'
  backend=Mock();backend.request.return_value={'savePath':'','libraries':[]}
  app=SimpleNamespace(target_path=old,backend=backend,events=queue.Queue())
  with patch('assistant.discover',return_value={'path':str(future)}):Assistant.auto_select_save(app,allow_missing=True)
  backend.request.assert_called_once_with('/api/sync-config',{'savePath':''})
  self.assertEqual(app.events.get_nowait()[1]['detectedSavePath'],str(future))
  self.save(B);app.target_path=str(future);app._pending_auto_save_path=str(future)
  backend.request.return_value={'savePath':str(future),'libraries':[]}
  with patch('assistant.discover',return_value={'path':str(future)}):Assistant.auto_select_save(app)
  self.assertEqual(backend.request.call_args.args,('/api/sync-config',{'savePath':str(future)}))
if __name__=='__main__':unittest.main()
