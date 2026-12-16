"""Agent research primitives: bounded literal source search and falsifiable experiment tasks."""
import re
from pathlib import Path

SPECIALISTS={
 'behavior':{'engine':'scenario','tools':['goal.generate','goal.search','roles','metamorphic'],'requires':['actions','oracle']},
 'compatibility':{'engine':'matrix','tools':['runtime.coverage','runtime.prepare','runtime.start'],'requires':['exact versions','runtime availability']},
 'performance':{'engine':'performance','tools':['capacity','profiler.summary','profiler.threads','profiler.compare'],'requires':['isolated host','representative workload','metric units']},
 'resilience':{'engine':'workbench','tools':['network.start','timing.crash','lifecycle','checkpoint.restore'],'requires':['owned fixtures','failure expectations']},
 'integrity':{'engine':'workbench','tools':['state','migration','roles','sqlite.inspect'],'requires':['complete balance/item/stock probes','conservation rules']},
 'concurrency':{'engine':'workbench','tools':['actors','timing.crash'],'requires':['synchronization points','Folia-aware plugin','ownership evidence']},
 'memory':{'engine':'workbench','tools':['heap.analyze','lifecycle'],'requires':['heap capture or lifecycle probes','owner identity']},
 'visual':{'engine':'workbench','tools':['layout.client','layout.audit','resources.audit'],'requires':['supported graphical client','reference layout/images']},
 'network':{'engine':'network target','tools':['runtime.prepare','network.start','record.start'],'requires':['backend nodes','proxy','forwarding configuration']},
 'dependencies':{'engine':'matrix dependency_sets','tools':['dependencies','dependencies.resolve'],'requires':['local dependency JAR catalog']},
 'research':{'engine':'external agent lease','tools':['source.search','evidence.read','research.task'],'requires':['observations','hypotheses','discriminating experiments']},
 'verification':{'engine':'fresh process replay','tools':['minimize','reproduction.create','repair'],'requires':['repeatable fixture','failure signature','regression suite']}}

def search(source,needle,*,limit=100,max_files=10000):
    if not isinstance(needle,str) or not needle or len(needle)>1000 or not 1<=limit<=1000 or not 1<=max_files<=10000:raise ValueError('Invalid search budget')
    root=Path(source).resolve();matches=[];count=0;size=0;truncated=False
    for base,dirs,files in __import__('os').walk(root):
        dirs[:]=sorted(d for d in dirs if d not in ('.git','node_modules','build','.enslab-downloads','.enslab-game-runs') and not (Path(base)/d).is_symlink())
        for name in sorted(files):
            p=Path(base)/name
            if p.is_symlink() or p.suffix not in ('.java','.kt','.py','.yml','.yaml','.json','.toml','.gradle','.kts'):continue
            count+=1;size+=p.stat().st_size
            if count>max_files or size>32*1024*1024:truncated=True;break
            for n,line in enumerate(p.read_text(encoding='utf-8',errors='replace').splitlines(),1):
                if needle in line:matches.append({'path':p.relative_to(root).as_posix(),'line':n,'text':line[:1000]})
                if len(matches)>=limit:truncated=True;break
            if truncated:break
        if truncated:break
    return {'matches':matches,'files_examined':count,'truncated':truncated,'match_type':'literal; not semantic proof'}

def task(finding,*,job_id,source=None):
    return {'id':job_id,'kind':'research','role':'research','feature':finding.get('feature') or 'unknown',
        'payload':{'finding':finding,'source':source,'instructions':['Separate observation from hypothesis','Cite exact local artifact/source locations or official external sources','Propose competing causes','Design discriminating experiments with expected outcomes','Do not mark an unexecuted experiment as passed'],
            'response_contract':{'observations':[],'hypotheses':[],'citations':[],'proposed_jobs':[],'remaining_unknowns':[]}}}

def evidence(engine,path,max_bytes=256*1024):
    root=engine.root;target=(root/path).resolve()
    if not target.is_relative_to(root) or target.is_symlink() or target.name.startswith(('broker-token','deep.sqlite')):raise ValueError('Evidence path is outside allowed artifacts')
    if not 1<=max_bytes<=2*1024*1024:raise ValueError('Invalid read limit')
    content=target.read_bytes()[:max_bytes];return {'path':str(target.relative_to(root)),'text':content.decode('utf-8',errors='replace'),'truncated':target.stat().st_size>max_bytes}
