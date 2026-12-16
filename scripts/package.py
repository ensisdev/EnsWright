#!/usr/bin/env python3
"""Package sources, prebuilt runtimes and evidence; exclude downloaded game data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tomllib
import zipfile

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--output')
args=parser.parse_args()
version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
target=Path(args.output).resolve() if args.output else ROOT.parent/f'EnsWright-{version}-source-and-binaries.zip'
if target.is_relative_to(ROOT):raise SystemExit('Archive output must be outside source tree')
manifest=json.loads((ROOT/'dist/SHA256.json').read_text())
for name,expected in manifest.items():
    with (ROOT/'dist'/name).open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=expected:raise SystemExit(f'JAR hash mismatch: {name}')
exclude={'.gradle','.kotlin','build','__pycache__','.enswright','.client-build-cache','.git','.venv','node_modules','.enslab-game-runs','.enslab-downloads'}
entries=0
with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
    for base,dirs,files in os.walk(ROOT):
        dirs[:]=sorted(name for name in dirs if name not in exclude and not name.endswith('.egg-info'))
        for name in sorted(files):
            path=Path(base)/name
            if path.is_symlink() or name.endswith(('.pyc','.download')):continue
            if name.startswith('.') and name not in ('.gitignore','.gitattributes','.editorconfig'):continue
            archive.write(path,Path('EnsWright')/path.relative_to(ROOT));entries+=1
with zipfile.ZipFile(target) as archive:
    bad=archive.testzip()
    if bad:raise SystemExit(f'Archive integrity failure: {bad}')
with target.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
print(json.dumps({'path':str(target),'version':version,'entries':entries,'bytes':target.stat().st_size,'sha256':sha,'verified_jars':len(manifest)},indent=2))
