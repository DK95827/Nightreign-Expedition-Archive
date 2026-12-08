from pathlib import Path
import tempfile,threading,unittest
from unittest.mock import Mock,patch
from native_paths import native_path
from wpf_overlay import WpfOverlay


class NativePaths(unittest.TestCase):
 def test_normal_path_unchanged(self):
  path=Path('bin/host.exe').absolute()
  self.assertEqual(native_path(path,config=True),str(path))
 def test_clr_config_suffix_also_counts_toward_limit(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);length=254-len(str(root))-len('/host.exe')-1
   folder=root/('n'*length);folder.mkdir();exe=folder/'host.exe';exe.touch()
   self.assertEqual(len(str(exe)),254)
   with patch('native_paths._short_existing',return_value=str(root/'host.exe')) as short:
    self.assertEqual(native_path(exe,config=True),str(root/'host.exe'));short.assert_called_once()
 def test_no_short_name_gives_clear_error_before_launch(self):
  with patch('native_paths._short_existing',return_value=''):
   with self.assertRaisesRegex(ValueError,'路径过长'):native_path('x'*270,config=True)
 def test_dead_host_is_not_restarted_on_each_render(self):
  overlay=WpfOverlay.__new__(WpfOverlay)
  overlay.lock=threading.RLock();overlay.closed=False;overlay.failed=False;overlay.process=Mock();overlay.process.poll.return_value=1;overlay.on_error=Mock();overlay._start=Mock()
  overlay._send({'command':'render'});overlay._send({'command':'render'})
  overlay._start.assert_not_called();overlay.on_error.assert_called_once();overlay.process.stdin.write.assert_not_called()


if __name__=='__main__':unittest.main()
