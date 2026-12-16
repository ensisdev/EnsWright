#!/usr/bin/env python3
"""Compile the intentional economic defect and corrected config as Java8 test JARs."""
import argparse,hashlib,json,subprocess,tempfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--javac',default='javac');a=p.parse_args()
api=ROOT/'.enslab-downloads/legacy-api/spigot-api-1.8.8-shaded.jar'
if hashlib.sha256(api.read_bytes()).hexdigest()!='2e192832b9ddb70d89b376559282969371d9b062110d5b93aa698ae9784f8608':raise SystemExit('Build legacy API first; pinned checksum mismatch')
with tempfile.TemporaryDirectory() as tmp:
 subprocess.run([a.javac,'--release','8','-encoding','UTF-8','-cp',str(api),'-d',tmp,*map(str,(ROOT/'deep-fixture/src/main/java').rglob('*.java'))],check=True)
 for fixed in [False,True]:
  name='EnsWright-DeepMarket'+('Fixed' if fixed else 'Fixture')+'.jar'
  with zipfile.ZipFile(ROOT/'dist'/name,'w',zipfile.ZIP_DEFLATED) as z:
   for f in Path(tmp).rglob('*.class'):z.write(f,f.relative_to(tmp))
   z.writestr('plugin.yml','name: EnsDeepMarket\nversion: 0.9.0\napi-version: 1.13\nmain: dev.ensisdev.enswright.deepfixture.DeepMarket\ncommands:\n  deepmarket:\n    description: Test market\n  deepreset:\n    description: Reset acceptance state\n')
   z.writestr('config.yml','duplicate-charge: '+('false' if fixed else 'true')+'\n')
manifest={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted((ROOT/'dist').glob('*.jar'))};(ROOT/'dist/SHA256.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps({'passed':True,'fixture_jars':{k:v for k,v in manifest.items() if 'DeepMarket' in k}},indent=2))
