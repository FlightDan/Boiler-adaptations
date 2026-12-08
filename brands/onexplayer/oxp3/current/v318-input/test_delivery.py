import hashlib, importlib.util, pathlib, tempfile, unittest
from unittest.mock import patch
HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('delivery', HERE / 'deploy.py')
d = importlib.util.module_from_spec(spec); spec.loader.exec_module(d)
class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=HERE); self.root = pathlib.Path(self.tmp.name)
        d.ROOT = self.root; self.src = self.root / 'staged'; self.src.mkdir()
        dmi = d.path('sys/class/dmi/id')
        dmi.mkdir(parents=True)
        (dmi / 'sys_vendor').write_text('ONE-NETBOOK')
        (dmi / 'product_name').write_text('ONEXPLAYER 3')
        for name in d.FILES: (self.src / name).write_bytes(name.encode())
        (self.src / 'SHA256SUMS').write_text(''.join(d.digest(self.src/n)+'  '+n+'\n' for n in d.FILES))
        self.receipt = d.digest(self.src / 'SHA256SUMS')
        for name in (d.STOCK, d.GYRO, d.LAUNCH, d.OLD):
            p = d.path(name); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(name)
        self.real_digest = d.digest
        def fake_digest(p):
            if p == d.path(d.STOCK): return d.EXPECTED_STOCK
            if p == d.path(d.GYRO): return d.EXPECTED_GYRO
            if p == d.path(d.LAUNCH): return '57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95'
            if p == d.path(d.OLD): return '7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e'
            return self.real_digest(p)
        self.calls=[]; self.fail=False
        def fake_system(*args):
            self.calls.append(args)
            if self.fail and args[0] == 'restart': self.fail=False; raise RuntimeError('synthetic restart failure')
        def fake_show(*args, **kwargs):
            command = '/var/lib/boiler-oxp3-v318-input/launch.sh' if d.path(d.DROP).exists() else ('/var/lib/oxp3-gyro-v1/launch.sh' if d.path(d.OLD).exists() else '/usr/bin/inputplumber')
            return 'path='+command+' ; argv[]='+command+' ;'
        self.patches=[patch.object(d,'digest',side_effect=fake_digest),patch.object(d,'system',side_effect=fake_system),patch.object(d.subprocess,'check_output',side_effect=fake_show),patch.object(d.os,'geteuid',return_value=0)]
        for p in self.patches: p.start()
    def tearDown(self):
        for p in reversed(self.patches): p.stop()
        self.tmp.cleanup()
    def test_gyro_install_restore(self):
        d.install(self.src,self.receipt); self.assertTrue(d.path(d.DROP).exists())
        d.restore(); self.assertFalse(d.path(d.BASE).exists()); self.assertTrue(d.path(d.OLD).exists())
    def test_other_model_refused_without_modification(self):
        d.path('sys/class/dmi/id/product_name').write_text('other')
        with self.assertRaisesRegex(RuntimeError, 'ONEXPLAYER 3'):
            d.install(self.src, self.receipt)
        self.assertFalse(d.path(d.BASE).exists())
        self.assertEqual(self.calls, [])

    def test_stock_install_restore(self):
        d.path(d.OLD).unlink(); d.install(self.src,self.receipt); d.restore(); self.assertFalse(d.path(d.DROP).exists())
    def test_failed_restart_rolls_back(self):
        self.fail=True
        with self.assertRaises(RuntimeError): d.install(self.src,self.receipt)
        self.assertFalse(d.path(d.DROP).exists()); self.assertFalse(d.path(d.BASE).exists()); self.assertEqual(sum(c[0]=='restart' for c in self.calls),2)
    def test_modified_metadata_blocks_restore(self):
        d.install(self.src,self.receipt); (d.path(d.BASE)/'SHA256SUMS').write_text('changed')
        with self.assertRaises(RuntimeError): d.restore()
        self.assertTrue(d.path(d.DROP).exists())
if __name__ == '__main__': unittest.main()
