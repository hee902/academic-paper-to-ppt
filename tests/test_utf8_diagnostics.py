"""Observe actual launcher output under a legacy Windows pipe code page."""
import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RUNTIME=Path(os.environ.get('ACADEMIC_PPT_RUNTIME',ROOT/'.runtime')).resolve()
WORK=Path(os.environ.get('ACADEMIC_PPT_WORKSPACE',Path.cwd()))

class Utf8Diagnostics(unittest.TestCase):
    def launch(self,argv,**changes):
        env=os.environ.copy();env.update(PYTHONUTF8='0',PYTHONIOENCODING='cp936',**changes)
        result=subprocess.run([sys.executable,'-B',str(ROOT/'scripts/studio.py'),*map(str,argv)],env=env,capture_output=True)
        self.assertNotIn(b'UnicodeEncodeError',result.stderr)
        return result,json.loads(result.stdout.decode('utf-8'))
    def test_cp936_pipe_preserves_unicode_path(self):
        path=WORK/'missing 中文 µV 🧪'
        result,data=self.launch(['status',path]);self.assertEqual(result.returncode,2);self.assertIn('🧪',data['message']);self.assertIn('µV',data['message'])
    def test_existing_error_code_is_preserved(self):
        result,data=self.launch(['status',WORK/'no-run']);self.assertEqual((result.returncode,data['code']),(2,'NO_RUN'))
    def test_missing_runtime_reports_resolved_path_without_installing(self):
        path=WORK/'not-created 运行时 🧪';self.assertFalse(path.exists())
        result,data=self.launch(['doctor'],ACADEMIC_PPT_RUNTIME=str(path))
        self.assertEqual((result.returncode,data['code']),(2,'RUNTIME_MISSING'));self.assertEqual(Path(data['runtime']),path.resolve());self.assertFalse(path.exists())
    def test_normalized_runtime_path_works(self):
        equivalent=str(RUNTIME/'..'/RUNTIME.name)
        result,data=self.launch(['status',WORK/'missing 🧪'],ACADEMIC_PPT_RUNTIME=equivalent)
        self.assertEqual((result.returncode,data['code']),(2,'NO_RUN'))
    def test_doctor_keeps_json_interface_under_cp936(self):
        result,data=self.launch(['doctor']);self.assertEqual(result.returncode,0);self.assertIsInstance(data,dict);self.assertTrue(data)

if __name__=='__main__':unittest.main(verbosity=2)
