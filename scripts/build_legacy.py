#!/usr/bin/env python3
"""Build Java8 bridge/fixture against pinned official Spigot 1.8.8 API, without Gradle."""
import argparse,hashlib,json,subprocess,sys,tempfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'python'))
from enswright.provision import fetch
p=argparse.ArgumentParser();p.add_argument('--javac',default='javac');p.add_argument('--cache',default=str(ROOT/'.enslab-downloads/legacy-api'));args=p.parse_args()
url='https://hub.spigotmc.org/nexus/content/repositories/snapshots/org/spigotmc/spigot-api/1.8.8-R0.1-SNAPSHOT/spigot-api-1.8.8-R0.1-20160221.082514-43-shaded.jar'
api=fetch(url,Path(args.cache)/'spigot-api-1.8.8-shaded.jar','2e192832b9ddb70d89b376559282969371d9b062110d5b93aa698ae9784f8608');dist=ROOT/'dist';dist.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    for module,name in [('legacy-bridge','EnsWright-LegacyBridge.jar'),('legacy-fixture','EnsWright-LegacyFixture.jar')]:
        classes=Path(tmp)/module;classes.mkdir();sources=sorted((ROOT/module/'src/main/java').rglob('*.java'))
        subprocess.run([args.javac,'--release','8','-encoding','UTF-8','-cp',str(api)+__import__('os').pathsep+str(dist/'EnsWright-Agent.jar'),'-d',str(classes),*[str(x) for x in sources]],check=True)
        with zipfile.ZipFile(dist/name,'w',zipfile.ZIP_DEFLATED) as jar:
            for file in classes.rglob('*.class'):jar.write(file,file.relative_to(classes))
            if module=='legacy-bridge':
                jar.write(ROOT/module/'src/main/resources/plugin.yml','plugin.yml')
                with zipfile.ZipFile(dist/'EnsWright-Agent.jar') as dependencies:
                    for entry in dependencies.infolist():
                        if entry.filename.startswith('com/google/gson/') and entry.filename.endswith('.class'):jar.writestr(entry.filename,dependencies.read(entry.filename))
            else:jar.writestr('plugin.yml','name: EnsWrightLegacyFixture\nversion: 0.8.0\napi-version: 1.13\nmain: dev.ensisdev.enswright.legacy.LegacyFixture\ncommands:\n  labmenu:\n    description: Open the legacy fixture menu\n')
manifest={file.name:hashlib.sha256(file.read_bytes()).hexdigest() for file in sorted(dist.glob('*.jar'))};(dist/'SHA256.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps({'passed':True,'java_release':8,'api_url':url,'api_sha256':hashlib.sha256(api.read_bytes()).hexdigest(),'jars':{name:manifest[name] for name in ('EnsWright-LegacyBridge.jar','EnsWright-LegacyFixture.jar')}},indent=2))
