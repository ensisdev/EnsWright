import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from enswright import Lab,LabError
from enswright.lab import OwnedProcess,Session
from enswright.jvm import command,client_command,DEFAULT_JVM_OPTIONS
from enswright.diagnostics import failure_context,doctor
from enswright.transport import StdioTransport
from enswright.discovery import inspect_jar

ROOT=Path(__file__).resolve().parents[1]

class PortabilityTests(unittest.TestCase):
    def test_owned_process_utf8_logs_survive_bad_bytes_and_inherit_environment(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'ENSWRIGHT_FIXTURE_INHERITED':'inherited'}):
            script="import os,sys;sys.stdout.buffer.write(('İstanbul ışık ✓ '+os.environ['ENSWRIGHT_FIXTURE_INHERITED']).encode('utf-8')+b'\\n');sys.stderr.buffer.write(b'legacy \\xff\\n');sys.stderr.buffer.flush()"
            owner=OwnedProcess([sys.executable,'-c',script],tmp)
            owner.process.wait(timeout=5);owner.stop()
            self.assertIn('İstanbul ışık ✓ inherited',list(owner.log))
            self.assertTrue(any('legacy ' in line for line in owner.log))
    def test_rpc_invalid_utf8_is_explicit_encoding_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            script="import sys;sys.stdin.readline();sys.stdout.buffer.write(b'@enswright \\xff\\n');sys.stdout.buffer.flush()"
            owner=OwnedProcess([sys.executable,'-c',script],tmp,stdout_pipe=True)
            try:
                transport=StdioTransport(owner.process,timeout=3)
                with self.assertRaises(LabError) as error:transport.request('anything')
                self.assertEqual(error.exception.code,'ENCODING_ERROR')
                with self.assertRaises(LabError) as later:transport.request('again')
                self.assertEqual(later.exception.code,'SESSION_BROKEN')
            finally:owner.stop()
    def test_mock_and_method_commands_share_defaults_and_allow_explicit_locale_override(self):
        launches=[]
        class Child:
            log=[]
            def __init__(self,argv,*args,**kwargs):self.process=object();launches.append(argv)
            def stop(self,*args,**kwargs):pass
        class Transport:
            def __init__(self,*a,**k):pass
            def request(self,operation,params):return {'operations':[]}
        with tempfile.TemporaryDirectory() as tmp,patch('enswright.lab.OwnedProcess',Child),patch('enswright.lab.StdioTransport',Transport):
            lab=Lab(tmp,'java',jvm_args=['-Dsample=true'])
            try:
                lab.mock('runtime.jar',jvm_args=['-Duser.language=tr','-Duser.country=TR'])
                lab.method('runtime.jar','target.jar')
                for argv in launches:
                    for flag in DEFAULT_JVM_OPTIONS:self.assertIn(flag,argv)
                    self.assertLess(argv.index('-Duser.language=en'),argv.index('-jar'))
                    self.assertIn('-Dsample=true',argv)
                self.assertGreater(launches[0].index('-Duser.language=tr'),launches[0].index('-Duser.language=en'))
            finally:lab.close()
    def test_client_direct_java_defaults_and_wrapper_preservation(self):
        argv=client_command(['C:\\Java\\bin\\java.exe','-Xmx1G','-cp','libs','Main'])
        self.assertIn('-Duser.language=en',argv);self.assertLess(argv.index('-Dfile.encoding=UTF-8'),argv.index('-cp'))
        self.assertEqual(client_command(['launch-client.bat','arg']),['launch-client.bat','arg'])
    def test_load_failure_preserves_remote_error_and_adds_jar_context(self):
        class Transport:
            def request(self,operation,params):raise LabError('EXECUTION_ERROR','PluginLoadException','wrapper')
        with tempfile.TemporaryDirectory() as tmp:
            session=Session(Path(tmp)/'session','mock',Transport())
            with self.assertRaises(LabError) as error:session.load_plugin(ROOT/'dist/EnsWright-Fixture.jar')
            self.assertEqual(error.exception.code,'EXECUTION_ERROR')
            self.assertEqual(error.exception.details['classification'],'unresolved')
            self.assertTrue(error.exception.details['plugin']['sha256'])
            session.close()
    def test_linkage_classification_requires_evidence(self):
        error=LabError('EXECUTION_ERROR','PluginLoadException')
        self.assertEqual(failure_context(error,[])['classification'],'unresolved')
        report=failure_context(error,['Caused by: java.lang.NoSuchMethodError: org.bukkit.someApi'])
        self.assertEqual(report['classification'],'api-or-dependency-linkage')
        self.assertIn('NoSuchMethodError',report['evidence'])
        self.assertEqual(failure_context(error,['UnsupportedClassVersionError','NoClassDefFoundError'])['classification'],'java-bytecode-mismatch')
    def test_descriptor_hints_do_not_imply_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar=Path(tmp)/'plugin.jar'
            with zipfile.ZipFile(jar,'w') as archive:
                archive.writestr('plugin.yml',"name: Fixture\napi-version: '1.21.11'\nfolia-supported: true\n")
                archive.writestr('Main.class',b'\xca\xfe\xba\xbe\x00\x00\x00\x41')
            report=inspect_jar(jar)
            self.assertEqual(report['api_version_hint'],'1.21.11');self.assertEqual(report['base_class_major_hint'],65)
    def test_doctor_grades_java_requirement_separately(self):
        with patch('enswright.diagnostics.subprocess.run',return_value=subprocess.CompletedProcess([],0,'','openjdk version "21.0.5"')):
            report=doctor('java')
            self.assertTrue(report['passed']);self.assertEqual(report['java']['major'],21)
            self.assertIn('not plugin compatibility',report['limits'][0])
        with patch('enswright.diagnostics.subprocess.run',return_value=subprocess.CompletedProcess([],0,'','openjdk version "17.0.20"')):
            self.assertFalse(doctor('java')['passed'])




class RuntimeLaunchTests(unittest.TestCase):
    def test_paper_and_direct_client_receive_the_same_jvm_defaults(self):
        launches=[]
        class Owner:
            log=[]
            def __init__(self,argv,*args,**kwargs):self.process=object();launches.append(argv)
            def stop(self,*args,**kwargs):pass
        class Transport:
            def __init__(self,*a,**kw):pass
            def wait_ready(self,*a,**kw):return {}
            def request(self,*a,**kw):return {}
        with tempfile.TemporaryDirectory() as tmp,patch('enswright.lab.OwnedProcess',Owner),patch('enswright.lab.HttpTransport',Transport):
            lab=Lab(tmp,'java');fixture=ROOT/'dist/EnsWright-Fixture.jar'
            try:
                session=lab.paper(fixture,fixture,accept_eula=True)
                session.launch_client(['java','-cp','libs','Main'])
                self.assertEqual(len(launches),2)
                for argv in launches:
                    self.assertIn('-Duser.language=en',argv);self.assertIn('-Dfile.encoding=UTF-8',argv)
            finally:lab.close()
    def test_actual_jvm_under_turkish_environment(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('validate_portability',ROOT/'scripts/validate_portability.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.validate(os.environ.get('ENSWRIGHT_JAVA','java'))
        self.assertTrue(result['passed'])
        self.assertEqual(result['cases']['normalized-defaults']['unicode'],'İstanbul ışık çığ öçşüğ ✓')

if __name__=='__main__':unittest.main()
