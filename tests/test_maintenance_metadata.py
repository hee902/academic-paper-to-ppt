"""A candidate manifest must identify the code version its hashes describe."""
import json,re,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from studio_core.common import PACKAGE_VERSION,VERSION

class MaintenanceMetadata(unittest.TestCase):
    def test_candidate_versions_are_consistent(self):
        read=lambda n:json.loads((ROOT/n).read_text(encoding='utf-8'))
        manifest=read('package-manifest.json');package=read('package.json');lock=read('package-lock.json')
        self.assertEqual(manifest['packageVersion'],PACKAGE_VERSION);self.assertEqual(manifest['engineVersion'],VERSION)
        from studio_core.portable import doctor
        self.assertEqual(doctor()['packageVersion'],PACKAGE_VERSION)
        self.assertEqual(package['version'],PACKAGE_VERSION);self.assertEqual(lock['version'],PACKAGE_VERSION);self.assertEqual(lock['packages']['']['version'],PACKAGE_VERSION)
        front=(ROOT/'SKILL.md').read_text(encoding='utf-8').split('---',2)[1]
        self.assertEqual(re.search(r'^  version: "([^"]+)"',front,re.M)[1],PACKAGE_VERSION)
        self.assertEqual(re.search(r'^  engine: "([^"]+)"',front,re.M)[1],VERSION)

if __name__=='__main__':unittest.main(verbosity=2)
