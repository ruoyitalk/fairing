"""Prepare the Linux offline layer and static JS. Only locked runtime files ship."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

here=Path(__file__).resolve().parent
lock=json.loads((here/'reading-lock.json').read_text())
dest=Path(sys.argv[1]).resolve()
wheels=dest/'wheels'
vendor=dest/'assets'
wheels.mkdir(parents=True,exist_ok=True)
vendor.mkdir(exist_ok=True)
js=dest/'vendor'
if not (js/'node_modules').exists():
    subprocess.run(['npm','install','--prefix',str(js),'--ignore-scripts','--no-audit','--no-fund']+
                   [f'{n}@{p["version"]}' for n,p in lock['js'].items()],check=True)
installed=json.loads((js/'package-lock.json').read_text())['packages']
for n,expected in lock['js'].items():
    entry=installed['node_modules/'+n]
    if entry['integrity']!=expected['integrity']:
        raise SystemExit('Unexpected JS release: '+n)
for f in ['epubjs/dist/epub.min.js','jszip/dist/jszip.min.js','pdfjs-dist/legacy/build/pdf.min.mjs',
          'pdfjs-dist/legacy/build/pdf.worker.min.mjs','pdfjs-dist/cmaps','pdfjs-dist/standard_fonts','pdfjs-dist/wasm']:
    src=js/'node_modules'/f
    if src.is_file():
        shutil.copy2(src,vendor/src.name)
    else:
        shutil.copytree(src,vendor/src.name,dirs_exist_ok=True)
for f in ['epubjs/license','jszip/LICENSE.markdown','pdfjs-dist/LICENSE']:
    shutil.copyfile(js/'node_modules'/f,vendor/(f.split('/')[0]+'-license.txt'))
missing=[p for p in lock['wheels'] if not (wheels/p).is_file()]
if missing:
    subprocess.run([sys.executable,'-m','pip','download','--dest',str(wheels),'--no-deps',
                    '--only-binary=:all:','--platform','manylinux2014_x86_64','--platform','manylinux_2_28_x86_64',
                    '--python-version','3.12','--implementation','cp','--abi','cp312']+
                   ['=='.join(f.split('-')[:2]) for f in missing],check=True)
if {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in wheels.iterdir()}!=lock['wheels']:
    raise SystemExit('Wheel digest mismatch')
print('offline assets ready')
