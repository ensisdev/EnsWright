"""Repair candidates must fix a reproducer and pass independent adversarial gates."""
import difflib
from pathlib import Path
import shutil
import json
from .experiments import apply_edits,command,fingerprint,EXCLUDES,child_path
from .errors import LabError


def repair_trials(plan,output):
    if not plan.get('test') or not plan.get('adversarial_tests'):raise ValueError('Repair trials require reproducer and independent adversarial test commands')
    source,output=Path(plan['project']).resolve(),Path(output).resolve()
    if output.is_relative_to(source) or output.exists() and any(output.iterdir()):raise ValueError('Use a new output directory outside source')
    output.mkdir(parents=True,exist_ok=True)
    candidates=plan.get('candidates',[])
    names=[c['name'] for c in candidates]
    if len(set(names))!=len(names) or 'baseline' in names:raise ValueError('Unique candidate names required')
    files=sorted({e['path'] for c in candidates for e in c.get('edits',[])})
    original=fingerprint(source,files);rows=[]
    for index,candidate in enumerate([{'name':'baseline','edits':[]},*candidates]):
        workspace=output/f'variant-{index}'
        shutil.copytree(source,workspace,ignore=lambda path,names:[n for n in names if n in EXCLUDES])
        row={'name':candidate['name'],'workspace':str(workspace),'eligible':False,'phases':[]};rows.append(row)
        try:
            apply_edits(workspace,candidate.get('edits',[]))
            for n,argv in enumerate(plan.get('build',[])):
                result=command(argv,workspace,output/f'{index}-build-{n}.log',plan.get('timeout_seconds',180))
                row['phases'].append({'phase':'build',**result})
                if result['timeout'] or result['exit_code']!=0:raise LabError('BUILD_FAILED','Candidate failed to build')
            for phase,commands in (('reproducer',plan['test']),('adversarial',plan['adversarial_tests'])):
                for n,argv in enumerate(commands):
                    result=command(argv,workspace,output/f'{index}-{phase}-{n}.log',plan.get('timeout_seconds',180))
                    row['phases'].append({'phase':phase,**result})
            row['eligible']=all(r['exit_code']==0 and not r['timeout'] for r in row['phases'])
            row['reproducer_failed']=any(r['phase']=='reproducer' and r['exit_code'] not in (0,None) and not r['timeout'] for r in row['phases'])
            if index==0 and (not row['reproducer_failed'] or any(r['timeout'] for r in row['phases'])):
                row['error']='Baseline must reproducibly fail a reproducer without timeout';break
            if index:
                diff=[]
                for relative in sorted({e['path'] for e in candidate.get('edits',[])}):
                    diff.extend(difflib.unified_diff(child_path(source,relative).read_text().splitlines(keepends=True),child_path(workspace,relative).read_text().splitlines(keepends=True),fromfile='a/'+relative,tofile='b/'+relative))
                patch=output/f'candidate-{index}.patch';patch.write_text(''.join(diff));row['patch']=str(patch)
        except (LabError,ValueError,OSError) as exc:
            row['error']=str(exc)
            if index==0:break
    valid_baseline=bool(rows[0].get('reproducer_failed')) and 'error' not in rows[0]
    report={'schema':'enswright.repair-trials/v1','baseline_reproduced':valid_baseline,'variants':rows,
        'accepted':[r['name'] for r in rows[1:] if r['eligible']] if valid_baseline else [],
        'source_unchanged':fingerprint(source,files)==original,'auto_merged':False,
        'limits':['Coding agent supplies candidate edits and independent test commands','Passing finite tests is not universal correctness proof','No performance claim is made for behaviorally different baseline code']}
    (output/'repair.json').write_text(json.dumps(report,indent=2));return report
