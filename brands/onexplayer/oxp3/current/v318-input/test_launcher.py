import hashlib, pathlib, subprocess, tempfile, unittest
HERE=pathlib.Path(__file__).resolve().parent
class LauncherFixture(unittest.TestCase):
    def test_stock_gyro_and_transitions(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            root=pathlib.Path(tmp); base=root/'base'; base.mkdir()
            stock=root/'stock'; gyro=root/'gyro'; old=root/'old'; conf=root/'gyro.conf'; module=root/'module'
            def exe(p, text): p.write_text('#!/bin/sh\n'+text+'\n'); p.chmod(0o755)
            exe(stock, 'if [ "$1" = --version ]; then echo "inputplumber 0.78.0"; else echo original-stock; fi')
            exe(gyro, 'if [ "$1" = --version ]; then echo gyro; else echo original-gyro; fi')
            exe(old, 'echo fallback-gyro')
            exe(base/'inputplumber-stock', 'echo patched-stock')
            exe(base/'inputplumber-gyro', 'echo patched-gyro')
            h=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            conf.write_text('ExecStart='+str(old)+'\n')
            (base/'SHA256SUMS').write_text(''.join(h(base/n)+'  '+n+'\n' for n in ('inputplumber-stock','inputplumber-gyro')))
            src=(HERE/'launch.sh').read_text()
            replacements={'/var/lib/boiler-oxp3-v318-input':str(base),'/usr/bin/inputplumber':str(stock),'/var/lib/oxp3-gyro-v1/inputplumber':str(gyro),'/var/lib/oxp3-gyro-v1/launch.sh':str(old),'/etc/systemd/system/inputplumber.service.d/oxp3-gyro-v1.conf':str(conf),'/sys/module/oxp3_bmi260':str(module),'246c9df39be0d375f4fb80a4ab0c737672d2ed26f872c9d3486e8b129feefdd1':h(stock),'1107d95c34863c7865cac64183673135098d77265a32763c22fc7efbc1893aa3':h(gyro),'57d5822fd1bc56c6dbba01d9775a30cffeb3ab3f47bfbfc778478edcba5bce95':h(old),'7f63d87e14553a7c274d99eb58d4ae292e56bc8a873f7b29a56d5ed3e0b1506e':h(conf)}
            for a,b in replacements.items(): src=src.replace(a,b)
            launcher=root/'launcher'; launcher.write_text(src); launcher.chmod(0o755)
            run=lambda: subprocess.check_output([str(launcher)],text=True).strip()
            self.assertEqual(run(),'patched-stock')
            module.mkdir(); self.assertEqual(run(),'patched-gyro')
            exe(base/'inputplumber-gyro', 'exit 127')
            (base/'SHA256SUMS').write_text(''.join(h(base/n)+'  '+n+'\n' for n in ('inputplumber-stock','inputplumber-gyro')))
            self.assertEqual(run(),'fallback-gyro')
            conf.unlink(); self.assertEqual(run(),'patched-stock')
            conf.write_text('changed\n'); self.assertEqual(run(),'original-stock')
            stock.write_text(stock.read_text()+'# changed\n'); self.assertEqual(run(),'original-stock')
if __name__=='__main__': unittest.main()
