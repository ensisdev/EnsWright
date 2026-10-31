import unittest
from redstonetest import Scenario,Suite
class FrameworkTests(unittest.TestCase):
 def test_snapshot(self):
  s=Scenario('menu').call('capabilities');suite=Suite('plugin').add('menu',s);s.call('metrics')
  self.assertEqual(len(suite.matrix([{'id':'mock','backend':'mock'}])['jobs'][0]['payload']['scenario']['steps']),1)
 def test_bounds(self):
  with self.assertRaises(ValueError):Suite('x').repeat([],cycles=0)
 def test_repeat_uses_fresh_roots_on_every_invocation(self):
  import tempfile
  from unittest.mock import patch
  suite=Suite('x');roots=[]
  def run(targets,**kw):roots.append(kw['root']);return {'passed':True}
  with tempfile.TemporaryDirectory() as root,patch.object(suite,'run',side_effect=run):
   suite.repeat([],root=root,cycles=2);suite.repeat([],root=root,cycles=2)
  self.assertEqual(len(set(roots)),4)
