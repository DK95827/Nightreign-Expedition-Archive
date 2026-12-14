import unittest,tempfile,sqlite3,contextlib,os,time
from pathlib import Path
from unittest.mock import patch
import library_guard as g

class LibrarySafety(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.addCleanup(self.tmp.cleanup)
  self.db=Path(self.tmp.name)/'reviews.sqlite'
  with contextlib.closing(sqlite3.connect(self.db)) as c:
   c.execute('create table reviews(id,tags,notes,ce)')
   c.execute('insert into reviews values(1,"","old",0)')
   c.commit()
 def test_two_valid_snapshots_and_skip_broken(self):
  for i in range(4):
   with contextlib.closing(sqlite3.connect(self.db)) as c:
    c.execute("update reviews set notes=?",(str(i),));c.commit()
   g.snapshot(self.db,'before-move-source')
  self.assertEqual(len(g.candidates(self.db)),2)
  g.candidates(self.db)[0].write_bytes(b'broken backup')
  self.db.write_bytes(b'broken db')
  with self.assertRaises(ValueError):g.recover(self.db,'库',lambda _:False)
  self.assertEqual(self.db.read_bytes(),b'broken db')
  g.recover(self.db,'库',lambda _:True)
  self.assertEqual(next(self.db.parent.glob('recovery/*/reviews.sqlite')).read_bytes(),b'broken db')
  with contextlib.closing(sqlite3.connect(self.db)) as c:
   self.assertEqual(c.execute('select notes from reviews').fetchone()[0],'2')
 def test_daily_before_first_change(self):
  with contextlib.closing(sqlite3.connect(self.db,factory=g.GuardedConnection)) as c:
   c.guarded_db=self.db
   c.execute('pragma journal_mode=wal')
   c.execute('select * from reviews').fetchall()
   self.assertFalse(g.candidates(self.db))
   for i in range(3):
    c.execute('update reviews set notes=?',(str(i),));c.commit()
   self.assertEqual(len(g.candidates(self.db)),1)
   with contextlib.closing(sqlite3.connect(g.candidates(self.db)[0])) as b:
    self.assertEqual(b.execute('select notes from reviews').fetchone()[0],'old')
 def test_no_backup_no_overwrite(self):
  self.db.write_bytes(b'corrupted')
  with self.assertRaises(ValueError):g.recover(self.db,'库',lambda _:True)
  self.assertEqual(self.db.read_bytes(),b'corrupted')
 def test_bad_new_backup_does_not_rotate(self):
  for _ in range(2):g.snapshot(self.db,'before-delete-match')
  previous=g.candidates(self.db)
  with patch.object(g,'valid',return_value=False),self.assertRaises(ValueError):g.snapshot(self.db,'before-delete-match')
  self.assertEqual(g.candidates(self.db),previous)
