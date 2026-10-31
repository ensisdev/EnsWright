"""Declarative agent testing framework backed by EnsLab environments."""
import copy,json
from pathlib import Path
from enslab import Lab
from enslab.deep import DeepTest,plan

class Scenario:
    def __init__(self,name):self.name=name;self.steps=[]
    def call(self,method,*,target='server',save=None,**params):
        step={'method':method,'target':target,'params':params}
        if save:step['save']=save
        self.steps.append(step);return self
    def equals(self,actual,expected):self.steps.append({'assert':{'actual':actual,'equals':expected}});return self
    def contains(self,actual,value):self.steps.append({'assert':{'actual':actual,'contains':value}});return self
    def build(self):return {'schema':'enslab.scenario/v1','name':self.name,'steps':copy.deepcopy(self.steps)}

class Sandbox:
    def __init__(self,runtime,plugins=(),*,root='.redstonetest',java=None):
        self.lab=Lab(root,java);self.runtime=runtime;self.plugins=plugins;self.session=None
    def __enter__(self):
        try:self.session=self.lab.mock(self.runtime,self.plugins);return self
        except BaseException:self.lab.close();raise
    def __exit__(self,*args):self.lab.close()
    def player(self,name):return self.session.player(name,create=True)
    def tick(self,count=1):return self.session.advance(count)
    def run(self,scenario):
        from enslab.scenario import execute
        return execute(self.session,scenario.build() if isinstance(scenario,Scenario) else scenario)

class Suite:
    def __init__(self,name):self.name=name;self.cases=[]
    def add(self,name,scenario,*,feature=None,setup=None):
        self.cases.append({'id':name,'feature':feature or name,'scenario':scenario.build() if isinstance(scenario,Scenario) else copy.deepcopy(scenario),'setup':setup});return self
    def matrix(self,targets,**options):return plan(targets,self.cases,**options)
    def run(self,targets,*,root='.redstonetest-suite',**options):
        engine=DeepTest(root)
        try:engine.submit(self.matrix(targets));return engine.run(**options)
        finally:engine.close()
    def repeat(self,targets,*,cycles=3,root='.redstonetest-cycles',**options):
        if not isinstance(cycles,int) or not 1<=cycles<=100:raise ValueError('cycles must be 1..100')
        import uuid
        run_root=Path(root)/uuid.uuid4().hex
        reports=[]
        for index in range(cycles):reports.append(self.run(targets,root=str(run_root/str(index)),**options))
        summary={'run_root':str(run_root),'cycles':cycles,'passed':False if any(r['passed'] is False for r in reports) else None if any(r['passed'] is None for r in reports) else True,'reports':reports}
        Path(root,'cycles.json').write_text(json.dumps(summary,indent=2));return summary

__all__=['Sandbox','Scenario','Suite','DeepTest']

import unittest,os
class PluginTestCase(unittest.TestCase):
    """Subclass and declare runtime/plugins, or set REDSTONETEST_RUNTIME."""
    runtime=None
    plugins=()
    java=None
    def setUp(self):
        import tempfile
        runtime=self.runtime or os.environ.get('REDSTONETEST_RUNTIME')
        if not runtime:raise RuntimeError('Declare runtime or REDSTONETEST_RUNTIME')
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.box=Sandbox(runtime,self.plugins,root=temp.name,java=self.java);self.box.__enter__();self.addCleanup(self.box.__exit__,None,None,None)
        self.server=self.box.session
__all__.append('PluginTestCase')
