"""Bootstrap the package-local runtime; scientific/visual review stays in Codex."""
import json,os,subprocess,sys
from pathlib import Path
# CLI diagnostics are a UTF-8 interface even when a calling shell supplies a
# legacy Windows pipe encoding. Child processes already use UTF-8 in common.py.
for stream in (sys.stdout,sys.stderr):
    if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='strict')
root=Path(__file__).resolve().parents[1]
runtime=Path(os.environ.get('ACADEMIC_PPT_RUNTIME',str(root/'.runtime'))).expanduser().resolve()
python=runtime/'venv/Scripts/python.exe'
if not python.is_file():
    print(json.dumps({'status':'blocked','code':'RUNTIME_MISSING','runtime':str(runtime),
        'message':'Local runtime missing. Run Python 3.12 scripts/setup.py --check; review INSTALLATION.md and authorize downloads before installation. Nothing was installed.'},ensure_ascii=False))
    raise SystemExit(2)
if Path(sys.prefix).resolve()!=(runtime/'venv').resolve():
    env=os.environ.copy();env.pop('PYTHONPATH',None);env.update(PYTHONNOUSERSITE='1',PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    raise SystemExit(subprocess.call([str(python),'-X','utf8',str(Path(__file__).resolve()),*sys.argv[1:]],env=env))
from studio_core.pipeline import main

if __name__ == '__main__':
    raise SystemExit(main())
