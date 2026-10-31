import hashlib,json,subprocess,tempfile,zipfile,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[1];api=root/'.enslab-downloads/spigot-api.jar';api.parent.mkdir(exist_ok=True)
if not api.exists():urllib.request.urlretrieve('https://hub.spigotmc.org/nexus/content/repositories/snapshots/org/spigotmc/spigot-api/1.8.8-R0.1-SNAPSHOT/spigot-api-1.8.8-R0.1-20160221.082514-43-shaded.jar',api)
assert hashlib.sha256(api.read_bytes()).hexdigest()=='2e192832b9ddb70d89b376559282969371d9b062110d5b93aa698ae9784f8608'
with tempfile.TemporaryDirectory() as tmp:
 subprocess.run(['java','com.sun.tools.javac.Main','--release','8','-cp',str(api),'-d',tmp,*map(str,(root/'reference-plugin/src/main/java').rglob('*.java'))],check=True)
 for fault in (False,True):
  dest=root/'dist'/('RedstoneReference'+('-Faulty' if fault else '')+'.jar')
  with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
   for p in Path(tmp).rglob('*.class'):z.write(p,p.relative_to(tmp))
   z.writestr('plugin.yml','name: RedstoneReference\nversion: 0.10.0\napi-version: 1.13\nmain: dev.ensisdev.redstonetest.reference.ReferencePlugin\ncommands:\n  rtref:\n    description: Reference laboratory\npermissions:\n  redstonetest.admin:\n    default: false\n')
   z.writestr('config.yml','double-charge: '+str(fault).lower()+'\nslow-work: false\nretain-player: false\n')
(root/'dist/SHA256.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'dist').glob('*.jar')},indent=2))
