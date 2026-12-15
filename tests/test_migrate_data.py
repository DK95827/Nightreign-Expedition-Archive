import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import core,migrate_data


class DataMigration(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
  self.new=self.root/'new';self.old=self.root/'old'
  for package,pid in [(self.new,'new-id'),(self.old,'old-id')]:
   package.mkdir();(package/'data').mkdir()
   core.atomic_json(package/'package.json',dict(application='NightreignPortable',packageId=pid,appVersion='test'))
  self.ws=self.old/'data/workspace'
  core.atomic_json(self.ws/'session.json',dict(packageId='old-id'))
  core.atomic_json(self.ws/'app/save-lab/reviewer/data/records.json',[{'id':'one'}])
  core.atomic_json(self.ws/'app/save-lab/legacy-library/data/records.json',[{'id':'legacy'}])
  core.atomic_json(self.ws/'app/save-lab/reviewer/data/libraries/lib_test/data/records.json',[{'id':'custom'}])
  core.atomic_json(self.ws/'shared/players.json',{'players':{'example':{'notes':'keep note'}}})
  core.atomic_json(self.ws/'shared/effective-rules.json',{'settings':{'suspectedMissing':2}})
  core.atomic_json(self.ws/'extra/assistant/settings.json',{'overlayX':123,'steamWebApiKey':'local private setting'})
  core.atomic_json(self.ws/'extra/assistant/round-mapping-outcomes.json',
                   {'schemaVersion':1,'rounds':{'test':{'method':'slot'}}})
  core.atomic_json(self.ws/'extra/manual-steam/web-jobs/old/status.json',{'obsolete':True})
  p=self.ws/'app/dead_component.exe';p.write_bytes(b'obsolete program')
  core.atomic_json(self.ws/'app/save-lab/reviewer/data/source-metadata.json',{'steam':[['match',2,'example']]})
  self.db=self.ws/'app/save-lab/reviewer/data/reviews.sqlite'
  self.connection=sqlite3.connect(self.db);self.connection.execute('PRAGMA journal_mode=WAL')
  self.connection.execute('CREATE TABLE manual_tags(value TEXT)');self.connection.execute("INSERT INTO manual_tags VALUES ('manual label')");self.connection.commit()
  p=self.new/'app/current.py';p.parent.mkdir();p.write_text('new code','utf8')
  import shutil
  guard=Path(__file__).resolve().parent.parent/'app/save-lab/reviewer/library_guard.py'
  if not guard.exists():guard=Path(__file__).resolve().parents[2]/'save-lab/reviewer/library_guard.py'
  dest=self.new/'app/save-lab/reviewer/library_guard.py';dest.parent.mkdir(parents=True)
  shutil.copy2(guard,dest)
  core.atomic_json(self.new/'program-manifest.json',{'app/current.py':core.sha(p)})
  p=self.root/'empty.json';core.atomic_json(p,[])
  for name in ('baseline.nrpack','current.nrpack'):core.snapshot({'main/records.json':p},self.new/'data'/name,'new-id')
 def tearDown(self):self.connection.close();self.temp.cleanup()
 def test_moves_only_data_to_new_code_and_keeps_source(self):
  before=core.sha(self.db);result=migrate_data.migrate(self.new,self.old)
  target=self.new/'用户数据'
  self.assertTrue(result['oldUntouched']);self.assertEqual(core.sha(self.db),before)
  self.assertEqual((self.new/'app/current.py').read_text(),'new code')
  self.assertFalse((target/'app/dead_component.exe').exists())
  self.assertFalse((target/'设置/manual-steam/web-jobs').exists())
  self.assertEqual(json.loads((target/'设置/assistant/settings.json').read_text())['overlayX'],123)
  self.assertEqual(json.loads((target/'设置/assistant/round-mapping-outcomes.json').read_text())
                   ['rounds']['test']['method'],'slot')
  self.assertEqual(json.loads((target/'layout.json').read_text())['version'],1)
  self.assertEqual(json.loads((self.new/'package.json').read_text())['packageId'],'new-id')
  with closing(sqlite3.connect(target/'战果数据库/现有库/reviews.sqlite')) as c:self.assertEqual(c.execute('SELECT value FROM manual_tags').fetchone()[0],'manual label')
  self.assertTrue((target/'战果数据库/现有库/libraries/lib_test/data/records.json').exists())
  self.assertTrue((target/'战果数据库/旧版库/data/records.json').exists())
  self.assertTrue((target/'战果数据库/现有库/source-metadata.json').exists())
  self.assertEqual(migrate_data.prepare_users(self.new),target)
 def test_modern_copy_and_expiry(self):
  import shutil,time
  target=migrate_data.prepare_users(self.new)
  source=self.root/'separate'/'用户数据'
  shutil.copytree(target,source)
  core.atomic_json(source/'玩家记录/players.json',{'test':True})
  for selected in (source,source.parent):
   backup=Path(migrate_data.migrate(self.new,selected)['backup'])
   self.assertTrue(json.loads((target/'玩家记录/players.json').read_text())['test'])
   manual=backup.with_name('迁移前数据-20000101-000000-ffffff')
   if not manual.exists():shutil.copytree(backup,manual)
   migrate_data.cleanup_backups(self.new,time.time()+71*3600)
   self.assertTrue(backup.exists())
   migrate_data.cleanup_backups(self.new,time.time()+73*3600)
   self.assertFalse(backup.exists())
   self.assertTrue(manual.exists() and target.exists() and source.exists())
 def test_existing_new_data_is_saved_separately(self):
  original=self.new/'用户数据/keep.json';core.atomic_json(original,{'newData':True})
  result=migrate_data.migrate(self.new,self.old)
  self.assertEqual(json.loads((Path(result['backup'])/'keep.json').read_text()),{'newData':True})
 def test_both_running_locations_are_rejected(self):
  for package in (self.old,self.new):
   with migrate_data.locked(package):
    with self.assertRaisesRegex(ValueError,'关闭'):migrate_data.migrate(self.new,self.old)
 def test_copy_failure_does_not_replace_existing_data(self):
  p=self.new/'用户数据/keep.txt';p.parent.mkdir();p.write_text('existing')
  with patch('migrate_data.copy_data_file',side_effect=OSError('copy failure')):
   with self.assertRaises(OSError):migrate_data.migrate(self.new,self.old)
  self.assertEqual(p.read_text(),'existing')
  self.assertFalse(list((self.new/'data').glob('migration-building-*')))
 def test_busy_destination_retries(self):
  target=migrate_data.prepare_users(self.new)
  original=migrate_data.os.replace
  attempts=[]
  def busy(source,destination):
   if Path(source)==target:
    attempts.append(1)
    if len(attempts)<3:raise PermissionError('still closing')
   return original(source,destination)
  with patch('migrate_data.os.replace',side_effect=busy):
   result=migrate_data.migrate(self.new,self.old)
  self.assertEqual(len(attempts),3)
  self.assertTrue((Path(result['backup'])/'layout.json').exists())
 def test_commit_failure_restores_existing_data(self):
  p=self.new/'用户数据/keep.txt';p.parent.mkdir();p.write_text('existing')
  replace=migrate_data.os.replace
  def fail_install(source,target):
   if Path(source).name=='ready':raise OSError('interrupted install')
   return replace(source,target)
  with patch('migrate_data.os.replace',side_effect=fail_install):
   with self.assertRaises(OSError):migrate_data.migrate(self.new,self.old)
  self.assertEqual(p.read_text(),'existing')
 def test_rejects_same_or_nested_location(self):
  with self.assertRaises(ValueError):migrate_data.migrate(self.new,self.new)
  with self.assertRaises(ValueError):migrate_data.migrate(self.new,self.new/'inside')
 def test_user_can_select_new_outer_bundle_folder(self):
  outer=self.root/'NEA';outer.mkdir();internal=outer/'程序文件'
  self.new.rename(internal)
  result=migrate_data.migrate(outer,self.old)
  self.assertTrue(result['newProgramPreserved'])
  self.assertTrue((internal/'app/current.py').is_file())


if __name__=='__main__':unittest.main()
