"""Exercise a cautious drift detector on throwaway Git worktrees; never update the atlas."""
from pathlib import Path
from collections import defaultdict
import json, subprocess as sp, tempfile, sys
repo=Path(sys.argv[1]).resolve()
atlas=Path(sys.argv[2])
result=json.loads(atlas.read_text())
refs=defaultdict(list)
for cap in result['capabilities']:
    for kind in ('source','test','docs'):
        for p in cap[kind]: refs[p].append((cap['id'],kind))
def git(root,*args):
    return sp.check_output(['git','-C',str(root),*args],text=True).strip()
def textedit(w,p,old,new):
    full=w/p
    s=full.read_text()
    assert old in s, f'{p}: {old}'
    full.write_text(s.replace(old,new,1))
def filemove(w):
    git(w,'mv','client/src/changelens/WindowBar.tsx','client/src/changelens/RangeBar.tsx')
    textedit(w,'client/src/changelens/ChangeLensView.tsx','"./WindowBar"','"./RangeBar"')
def deletion(w):
    git(w,'rm','server/tests/test_changed_paths.py')
def behavior(w):
    textedit(w,'engine/src/srcly/ops/route-path.ts','!params.edge','params.edge.length > 400')
def unrelated(w):
    f=w/'README.md'
    f.write_text(f.read_text()+'\nThis line is an unrelated atlas control.\n')
def nonsemantic(w):
    textedit(w,'engine/src/srcly/ops/route-path.ts','export function routePathOp','\nexport function routePathOp')
cases=[
 ('Tracked entry point moves',filemove,'change-review','propose rebind'),
 ('Verification file removed',deletion,'change-review','verification missing'),
 ('Evidence-bearing operation changes',behavior,'trace-value','recheck evidence'),
 ('Unrelated README copy',unrelated,None,'no action'),
 ('Blank line inside a watched source file',nonsemantic,'trace-value','recheck evidence'),
]
rows=[]
with tempfile.TemporaryDirectory(prefix='atlas-drift-') as tmp:
    for i,(label,mutate,cap,expected) in enumerate(cases):
        w=Path(tmp)/str(i)
        git(repo,'worktree','add','--detach',str(w),result['revision'])
        try:
            mutate(w)
            git(w,'add','-A')
            changes=git(w,'diff','--cached','--name-status','-M').splitlines()
            alerts=[]
            for change in changes:
                status,path,*more=change.split('\t')
                for group,kind in refs.get(path,[]):
                    action=('propose rebind' if status.startswith('R') else
                            'verification missing' if status=='D' and kind=='test' else
                            'entry missing' if status=='D' else 'recheck evidence')
                    alerts.append(dict(group=group,kind=kind,path=path,action=action,
                                       replacement=more[0] if more else None))
            correct=any(a['group']==cap and a['action']==expected for a in alerts) if cap else not alerts
            assert correct,(label,changes,alerts)
            rows.append(dict(case=label,changes=changes,alerts=alerts,passed=True,
                             limitation='Expected false positive of file-level detection' if i==4 else None))
        finally:
            git(repo,'worktree','remove','--force',str(w))
output=atlas.parent/'drift-results.json'
output.write_text(json.dumps(rows,indent=2)+'\n')
print(json.dumps(rows,indent=2))
