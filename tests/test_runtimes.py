import copy,io,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from enslab.runtimes import catalog,versions,resolve,prepare,verify,start,matrix,java_policy
from enslab import Lab,LabError
ROOT=Path(__file__).resolve().parents[1]

class RuntimeTests(unittest.TestCase):
    def jar(self,path):
        with zipfile.ZipFile(path,'w') as z:z.writestr('META-INF/MANIFEST.MF','Manifest-Version: 1.0\n\n')
        return path
    def test_catalog_separates_provider_and_bridge_support(self):
        c=catalog()['families'];self.assertGreaterEqual(len(c),12);self.assertTrue(c['purpur']['bridge']);self.assertFalse(c['folia']['bridge']);self.assertEqual(c['forge']['provider'],'external');self.assertEqual(c['fabric']['content'],'mods')
    def test_fill_resolution_pins_build_and_verifies_provider_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar=self.jar(Path(tmp)/'download.jar')
            metadata={'id':42,'channel':'STABLE','downloads':{'server:default':{'name':'paper.jar','url':'https://example.invalid/paper.jar','checksums':{'sha256':'abc'}}}}
            with patch('enslab.runtimes.get_json',return_value=metadata),patch('enslab.runtimes.fetch',return_value=jar) as fetch:
                r=resolve('paper','1.21.8',tmp);self.assertEqual(r['build'],'42');self.assertEqual(fetch.call_args.args[2],'abc');self.assertEqual(r['integrity'][0]['basis'],'provider-checksum')
            metadata['channel']='ALPHA'
            with patch('enslab.runtimes.get_json',return_value=metadata),self.assertRaises(ValueError):resolve('paper','26.3',tmp)
    def test_purpur_does_not_claim_md5_is_upstream_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar=self.jar(Path(tmp)/'purpur.jar')
            with patch('enslab.runtimes.get_json',return_value={'version':'1.21.8','build':'2497','md5':'abc'}),patch('enslab.runtimes.fetch',return_value=jar) as fetch:
                r=resolve('purpur','1.21.8',tmp);self.assertEqual(r['integrity'][0]['algorithm'],'md5');self.assertEqual(fetch.call_args.args[3],'md5');self.assertEqual(len(r['sha256']),64)
    def test_provider_version_lists_are_unverified(self):
        with patch('enslab.runtimes.get_json',return_value={'versions':{'1.21':['1.21.8','1.21.4']}}):
            r=versions('paper');self.assertEqual(r['versions'],['1.21.8','1.21.4']);self.assertEqual(r['availability'],'provider-listed-unverified')
    def test_version_and_build_reject_url_injection(self):
        for v in ['../x','1.21.8/evil','https://x','', 'a'*81]:
            with self.assertRaises(ValueError):resolve('paper',v,'.cache')
        with self.assertRaises(ValueError):resolve('paper','1.21.8','.cache',build='latest?x')
    def test_java_policy_handles_new_year_versioning(self):
        self.assertEqual(java_policy('paper','26.2'),25);self.assertEqual(java_policy('paper','1.21.8'),21);self.assertEqual(java_policy('velocity','4.1.2-SNAPSHOT'),25)
    def test_external_prepare_verify_detects_content_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);jar=self.jar(tmp/'input.jar');out=tmp/'prepared'
            prepared=prepare('canvas','1.21.11',tmp/'cache',out,accept_eula=True,jar=jar)
            r=verify(prepared['manifest']);self.assertTrue(r['passed']);self.assertIn('127.0.0.1',(out/'server.properties').read_text());self.assertEqual(r['runtime']['launch_state'],'prepared-not-started')
            (out/'server.jar').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'changed'):verify(prepared['manifest'])
    def test_mod_plugin_and_eula_guards(self):
        with self.assertRaises(ValueError):prepare('vanilla','1.21.8','.cache','unused',accept_eula=True,plugins=['x.jar'])
        with self.assertRaises(ValueError):prepare('paper','1.21.8','.cache','unused',accept_eula=True,mods=['x.jar'])
        with self.assertRaises(LabError):prepare('paper','1.21.8','.cache','unused')
    def test_external_argfiles_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);args=tmp/'args.txt';args.write_text('-version')
            result=prepare('neoforge','1.21.8',tmp/'cache',tmp/'prepared',accept_eula=True,launch_files=[{'path':str(args),'target':'libraries/args.txt'}],argv=['@{runtime}/libraries/args.txt'])
            self.assertIn(str(tmp/'prepared'),result['runtime']['argv'][0]);self.assertTrue(verify(result['manifest'])['passed'])
            with self.assertRaises(ValueError):prepare('forge','1.21.8',tmp/'cache',tmp/'bad',accept_eula=True,launch_files=[{'path':str(args),'target':'../escape'}],argv=['-version'])
    def test_java_guard_runs_before_start_and_folia_bridge_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);jar=self.jar(tmp/'x.jar');artifact={'schema':'enslab.runtime-artifact/v1','family':'folia','version':'1.21.8','server_jar':str(jar),'java_recommended':21}
            with patch('enslab.runtimes.resolve',return_value=artifact):prepared=prepare('folia','1.21.8',tmp/'cache',tmp/'out',accept_eula=True)
            lab=Lab(tmp/'lab')
            try:
                with patch('enslab.diagnostics.doctor',return_value={'java':{'major':17}}),self.assertRaises(LabError):start(lab,prepared['manifest'],agent='x.jar')
                with patch('enslab.diagnostics.doctor',return_value={'java':{'major':21}}),self.assertRaises(ValueError):start(lab,prepared['manifest'],mode='bridge',bridge='x.jar')
            finally:lab.close()
    def test_matrix_does_not_mark_preparation_as_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('enslab.runtimes.prepare',side_effect=[{'manifest':'first.json'},ValueError('not available')]):
                report=matrix({'cases':[{},{}]},Path(tmp)/'matrix')
                self.assertFalse(report['passed']);self.assertEqual(report['scope'],'preparation-only');self.assertEqual(report['cases'][1]['error']['message'],'not available')

    def test_native_jfr_does_not_invent_hook_coverage(self):
        import time
        from enslab.profiler import Profiler
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'NativeFixture.java'
            source.write_text('class NativeFixture {public static void main(String[] a)throws Exception{Thread.sleep(100);System.out.println("NATIVE_READY");new java.io.BufferedReader(new java.io.InputStreamReader(System.in)).readLine();}}')
            p=Profiler(root/'lab')
            try:
                result=p.call('process.start',native=True,argv=['--source','17',str(source)],cwd=str(root),stop_command='stop')
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    status=p.call('process.status',capture=result['capture'])
                    if 'NATIVE_READY' in status['logs']:break
                    if not status['running']:self.fail(str(status))
                    time.sleep(.1)
                else:self.fail('Native fixture did not become ready')
                p.call('process.stop',capture=result['capture']);r=p.call('process.collect',capture=result['capture'])
                self.assertIsNone(r['coverage']);profile=p.get(r['profile']);self.assertFalse(profile['native_capture']['custom_hooks']);self.assertTrue(profile['spans'] or profile['samples'])
            finally:p.close()

    def test_auto_java25_uses_native_jfr_without_agent(self):
        from enslab.profiler import Profiler
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);jar=self.jar(tmp/'x.jar')
            artifact={'family':'paper','version':'26.2','server_jar':str(jar),'java_recommended':25}
            with patch('enslab.runtimes.resolve',return_value=artifact):prepared=prepare('paper','26.2',tmp/'cache',tmp/'out',accept_eula=True)
            lab=Lab(tmp/'lab')
            try:
                with patch('enslab.diagnostics.doctor',return_value={'java':{'major':25}}),patch.object(lab.profiler,'call',return_value={'capture':'native'}) as launch:
                    result=start(lab,prepared['manifest']);self.assertEqual(result['mode'],'native');self.assertTrue(launch.call_args.kwargs['native']);self.assertNotIn('agent',launch.call_args.kwargs)
            finally:lab.close()
    def test_external_inputs_cannot_overwrite_managed_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);source=tmp/'x.txt';source.write_text('value')
            with self.assertRaisesRegex(ValueError,'collides'):
                prepare('neoforge','1.21.8',tmp/'cache',tmp/'out',accept_eula=True,launch_files=[{'path':str(source),'target':'server.properties'}],argv=['-version'])
    def test_eula_requires_a_boolean_true(self):
        with self.assertRaises(LabError):prepare('paper','1.21.8','cache','unused',accept_eula='false')
    def test_transient_provider_metadata_failure_is_retried(self):
        import urllib.error
        from enslab.provision import get_json
        with patch('urllib.request.urlopen',side_effect=[urllib.error.HTTPError('https://example.invalid',503,'temporary',None,None),io.BytesIO(b'{"ok":true}')]) as opened,patch('enslab.provision.time.sleep'):
            self.assertEqual(get_json('https://example.invalid'),{'ok':True});self.assertEqual(opened.call_count,2)
