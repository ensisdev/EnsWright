#!/usr/bin/env python3
"""Offline agent rebuild against dependencies already bundled in the release JAR.
Normal source dependency build remains :jvm-agent:jar. No dependency download occurs.
"""
import argparse,hashlib,json,os,subprocess,tempfile,zipfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--javac',default='javac');args=p.parse_args()
jar=ROOT/'dist/EnsWright-Agent.jar';before=hashlib.sha256(jar.read_bytes()).hexdigest()
with tempfile.TemporaryDirectory() as tmp:
    classes=Path(tmp)/'classes';classes.mkdir()
    sources=sorted((ROOT/'jvm-agent/src/main/java').rglob('*.java'))
    compiler=[args.javac] if shutil.which(args.javac) else ['java','-m','jdk.compiler/com.sun.tools.javac.Main']
    subprocess.run([*compiler,'--release','17','-encoding','UTF-8','-cp',str(jar),'-d',str(classes),*[str(x) for x in sources]],check=True)
    target=Path(tmp)/'EnsWright-Agent.jar'
    with zipfile.ZipFile(jar) as old,zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as out:
        for item in old.infolist():
            if not item.filename.startswith('dev/ensisdev/enswright/agent/') and item.filename not in ('META-INF/enswright-agent.json','META-INF/enswright-bootstrap.jar'):out.writestr(item,old.read(item.filename))
        bootstrap=Path(tmp)/'enswright-bootstrap.jar'
        with zipfile.ZipFile(bootstrap,'w',zipfile.ZIP_DEFLATED) as boot:
            for file in sorted(classes.rglob('HookRuntime*.class')):boot.write(file,file.relative_to(classes))
        out.write(bootstrap,'META-INF/enswright-bootstrap.jar')
        for file in sorted(classes.rglob('*.class')):
            if not file.name.startswith('HookRuntime'):out.write(file,file.relative_to(classes))
        out.writestr('META-INF/enswright-agent.json',json.dumps({'version':'0.6.0','java_release':17,'dependency_source':'unchanged classes from distributed Agent JAR','input_jar_sha256':before}))
    jar.write_bytes(target.read_bytes())
manifest=ROOT/'dist/SHA256.json';hashes=json.loads(manifest.read_text());hashes[jar.name]=hashlib.sha256(jar.read_bytes()).hexdigest();manifest.write_text(json.dumps(hashes,indent=2)+'\n')
print(json.dumps({'agent':str(jar),'sha256':hashes[jar.name],'java_release':17}))
