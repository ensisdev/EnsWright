import io,json,subprocess,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from enswright import Lab
from enswright.runtimes import java_policy,canonical_family,prepare,coverage,resolve
from enswright.legacy_providers import leaf_resolve,bungee_resolve
from enswright.provision import paperclip_bootstrap
ROOT=Path(__file__).resolve().parents[1]
class LegacyVersionTests(unittest.TestCase):
 def test_java_bands(self):
  for version,major in [('1.8',8),('1.8.8',8),('1.12.2',8),('1.16.5',8),('1.17.1',16),('1.18.2',17),('1.20.4',17),('1.20.5',21),('1.21.11',21),('26.3',25)]:self.assertEqual(java_policy('paper',version),major,version)
 def test_bukkit_means_craftbukkit_not_an_api_jar(self):
  self.assertEqual(canonical_family('Bukkit'),'craftbukkit');self.assertEqual(canonical_family('BungeeCords'),'bungeecord')
 def test_leaf_experimental_requires_explicit_flag(self):
  meta={'version':'1.21.8','build':175,'channel':'experimental','downloads':{'primary':{'name':'leaf.jar','sha256':'abc'}}}
  with patch('enswright.legacy_providers.get_json',return_value=meta),self.assertRaises(ValueError):leaf_resolve('1.21.8','175','cache',False)
  with patch('enswright.legacy_providers.get_json',return_value=meta),patch('enswright.legacy_providers.fetch',return_value=Path('leaf.jar')):
   result=leaf_resolve('1.21.8','175','cache',True);self.assertEqual(result[1],'175');self.assertEqual(result[2][0]['expected'],'abc')
 def test_bungee_is_pinned_to_jenkins_build_not_mc_version(self):
  with patch('enswright.legacy_providers.get_json',return_value={'number':2107,'artifacts':[{'fileName':'BungeeCord.jar','relativePath':'bootstrap/target/BungeeCord.jar'}]}),patch('enswright.legacy_providers.fetch',return_value=Path('BungeeCord.jar')) as download:
   r=bungee_resolve('latest','cache');self.assertEqual(r[1],'2107');self.assertIn('/2107/artifact/',download.call_args.args[0])
 def test_legacy_paperclip_prefetch_uses_pinned_hash(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);server=root/'paper.jar';source=root/'mojang.jar';source.write_bytes(b'fixture')
   with zipfile.ZipFile(server,'w') as jar:jar.writestr('patch.properties','version=1.8.8\nsourceUrl=https\\://example.invalid/server.jar\noriginalHash='+'A'*64+'\n')
   with patch('enswright.provision.fetch',return_value=source) as download:
    result=paperclip_bootstrap(server,root/'run',root/'cache');self.assertTrue(result['prepared']);self.assertEqual(download.call_args.args[2],'a'*64);self.assertEqual(Path(result['path']).name,'mojang_1.8.8.jar')
 def test_coverage_does_not_invent_a_folia_1_8_release(self):
  manifest={'latest':{'release':'26.3'},'versions':[{'id':'1.8','type':'release'},{'id':'1.8.8','type':'release'},{'id':'26.3','type':'release'}]}
  with patch('enswright.runtimes.get_json',return_value=manifest),patch('enswright.runtimes.versions',return_value={'versions':['26.3']}):
   r=coverage(families=['folia']);self.assertEqual(r['rows'][0]['availability'],'not-published-by-provider');self.assertEqual(r['rows'][-1]['availability'],'provider-listed-unverified')
 def test_coverage_separates_proxy_builds_and_protocols(self):
  manifest={'latest':{'release':'1.8.8'},'versions':[{'id':'1.8.8','type':'release'}]}
  with patch('enswright.runtimes.get_json',return_value=manifest),patch('enswright.runtimes.versions',return_value={'versions':['2107']}):
   row=coverage(families=['bungeecord'])['rows'][0];self.assertEqual(row['game_version'],'1.8.8');self.assertEqual(row['proxy_build_versions'],['2107']);self.assertEqual(row['availability'],'proxy-target-unverified')
 def test_java8_jars_are_really_java8_bytecode(self):
  for name in ['EnsWright-LegacyBridge.jar','EnsWright-LegacyFixture.jar','EnsWright-DeepMarketFixture.jar','EnsWright-DeepMarketFixed.jar']:
   with zipfile.ZipFile(ROOT/'dist'/name) as jar:
    for file in jar.namelist():
     if file.endswith('.class'):self.assertLessEqual(int.from_bytes(jar.read(file)[6:8],'big'),52,file)
 def test_legacy_json_title_regression_in_node(self):
  result=subprocess.run(['node','--test',str(ROOT/'bot-runtime/test-components.mjs')],capture_output=True,text=True,timeout=10);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
 def test_profiles_are_paged_and_filterable(self):
  from enswright.profiles import profiles
  result=profiles(family='bukkit',game_version='1.8.8');self.assertTrue(result['profiles']);self.assertTrue(all(r['family']=='craftbukkit' for r in result['profiles']))
 def test_flat_settings_follow_the_world_format_transition(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);jar=root/'server.jar'
   with zipfile.ZipFile(jar,'w') as z:z.writestr('META-INF/MANIFEST.MF','Manifest-Version: 1.0\n')
   for version in ['1.8.8','1.12.2','1.16.5']:
    r=prepare('paper',version,root/'cache',root/version,jar=jar,bootstrap=False,accept_eula=True)
    settings=dict(line.split('=',1) for line in (root/version/'server.properties').read_text().splitlines())
    if version=='1.16.5':self.assertEqual(json.loads(settings['generator-settings'])['biome'],'minecraft:plains')
    else:self.assertTrue(settings['generator-settings'].startswith('3;'))
 def test_java21_is_rejected_before_launching_a_1_8_server(self):
  from enswright.runtimes import start
  from enswright.errors import LabError
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);jar=root/'server.jar'
   with zipfile.ZipFile(jar,'w') as z:z.writestr('META-INF/MANIFEST.MF','Manifest-Version: 1.0\n')
   r=prepare('paper','1.8.8',root/'cache',root/'server',jar=jar,bootstrap=False,accept_eula=True)
   lab=Lab(root/'lab')
   try:
    with patch('enswright.diagnostics.doctor',return_value={'java':{'major':21}}):
     with self.assertRaises(LabError):start(lab,r['manifest'])
   finally:lab.close()
 def test_proxy_templates_reject_public_backend_addresses(self):
  for address in ['example.com:25565','0.0.0.0:25565','127.0.0.1:0']:
   with self.assertRaises(ValueError):prepare('velocity','3.4.0-SNAPSHOT','unused','unused',backends={'lobby':address})
 def test_console_collection_cannot_manufacture_performance_data(self):
  from enswright.profiler_process import ConsoleCapture
  from types import SimpleNamespace
  capture=ConsoleCapture.__new__(ConsoleCapture);capture.id='fixture';capture.directory=Path('.');capture.owner=SimpleNamespace(process=SimpleNamespace(poll=lambda:0),log=[])
  result=capture.collect();self.assertIsNone(result['profile']);self.assertIsNone(result['coverage']);self.assertFalse(result['measurements_available'])
