"""Build and benchmark four Srcly navigation maps from a checkout."""
import collections as co
import hashlib as hs
import json
import math
from pathlib import Path
import re
import subprocess as sp
import sys
from urllib.parse import quote
import networkx as nx

HERE = Path(__file__).resolve().parent
ROOT, GRAPH, OUT = map(Path, sys.argv[1:4])
OUT.mkdir(parents=True, exist_ok=True)
def git(*args, root=ROOT):
    return sp.check_output(['git','-C',str(root),*args], text=True).strip()
rev=git('rev-parse','HEAD')
tracked=git('ls-files').splitlines()
trackedset=set(tracked)
SOURCE={'.ts','.tsx','.js','.jsx','.mjs','.cjs','.py','.rs','.go','.css','.scss','.md','.html','.toml','.yaml','.yml','.json'}
files=[p for p in tracked if Path(p).suffix in SOURCE and not p.endswith(('pnpm-lock.yaml','package-lock.json'))]
role=lambda p: 'test' if re.search(r'(?:^|/)(?:tests?|__tests__|e2e)/|(?:^|/)test_|\.(?:test|spec)\.',p) else 'docs' if p.endswith('.md') else 'source'
pathkey=lambda p:' '.join(Path(p).parts)
def read(p):
    try: return (ROOT/p).read_text(errors='replace')
    except OSError: return ''
def data(name):
    return [line.split('\t') for line in (HERE/name).read_text().splitlines() if line]
def guard(p):
    assert p in trackedset, p
    return p
def anchor(p):
    txt=read(p)
    pat=r'^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:def|function|class|interface|type)\s+([A-Za-z_][\w]*)'
    result=[(i,m.group(1)) for i,l in enumerate(txt.splitlines(),1) if (m:=re.match(pat,l))]
    return result
def navlinks(ps):
    return [guard(p) for p in ps.split('|')]
capabilities=[dict(id=i,title=t,summary=s,source=navlinks(imp),test=navlinks(test),docs=navlinks(docs)) for i,t,s,imp,test,docs in data('capabilities.tsv')]
recipes=[dict(id=i,title=t,summary=s,source=navlinks(imp),test=navlinks(test),command=cmd) for i,t,s,imp,test,cmd in data('recipes.tsv')]
tasks=[dict(id=i,question=q,source=[guard(p) for p in imp.split(',')],test=[guard(p) for p in test.split(',')],track=c) for i,q,imp,test,c in data('tasks.tsv')]

graph=json.loads(GRAPH.read_text())
nodes={n['id']:n for n in graph['nodes']}
def owning_file(i):
    n=nodes.get(i,{})
    if n.get('kind')=='file': return n.get('path')
    if n.get('kind')=='symbol': return owning_file(n['parent'])
    return None
all_resolved=sorted({n['path'] for n in graph['nodes'] if n['kind']=='file' and n.get('path') in trackedset})
directed={(a,b) for e in graph['edges'] if (a:=owning_file(e['source'])) in trackedset and (b:=owning_file(e['target'])) in trackedset and a!=b}
net=nx.Graph()
net.add_nodes_from(all_resolved)
net.add_edges_from(sorted({tuple(sorted((a,b))) for a,b in directed}))
active=net.subgraph([n for n in net if net.degree(n)>0]).copy()
clusters=sorted(nx.community.louvain_communities(active,seed=17,resolution=1.0),key=lambda s:(-len(s),min(s)))
isolates=sorted(set(all_resolved)-set(active))
clusters_=[]
for n,c in enumerate(clusters,1):
    families=co.Counter('/'.join(Path(p).parts[:3]) for p in sorted(c))
    main=families.most_common(1)[0][0]
    hubs=sorted(c,key=lambda p:(-sum(1 for x in net[p] if x in c),p))[:5]
    clusters_.append(dict(id=f'g{n:02}',title=main,paths=sorted(c),hubs=hubs,purity=round(100*families[main]/len(c)),size=len(c),families=families.most_common(4)))
cluster_for={p:c for c in clusters_ for p in c['paths']}
source_to_test=lambda p: role(p)=='test'
cap_for=co.defaultdict(list)
rec_for=co.defaultdict(list)
for c in capabilities:
    for k in ('source','test'):
        for p in c[k]: cap_for[p].append(c)
for c in recipes:
    for k in ('source','test'):
        for p in c[k]: rec_for[p].append(c)

atlasdirs=co.defaultdict(list)
for p in tracked:
    parts=Path(p).parts
    atlasdirs['/'.join(parts[:min(3,len(parts)-1)]) or '(root)'].append(p)
folder_cards=[dict(id=k,count=len(vals),paths=sorted(vals),examples=sorted(vals,key=lambda p: (role(p)!='docs',-net.degree(p) if p in net else 0,p))[:6])
              for k,vals in sorted(atlasdirs.items(),key=lambda x:(-len(x[1]),x[0]))]

def tok(s):
    s=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',s)
    out=re.findall(r'[a-z0-9]+',s.lower())
    stop=set('a an and are as at be by can do does for from how i in is it its of on or that the this to was what when where which with without me'.split())
    return [w[:-1] if len(w)>4 and w.endswith('s') and not w.endswith(('ss','us')) else w for w in out if len(w)>1 and w not in stop]
def rename_doc_fields(lines):
    hints=co.defaultdict(list)
    heading=''
    for line in lines:
        if line.startswith('#'): heading=line.lstrip('# ').strip()
        if not line.startswith('|'): continue
        for p in re.findall(r'[\w./-]+\.(?:py|ts|tsx|mjs|md)(?![\w.])',line):
            if p in trackedset: hints[p].append(heading+' '+line)
    return hints
hints=rename_doc_fields(read('docs/CODE_MAP.md').splitlines())
pathtext={p:pathkey(p)+' '+Path(p).stem for p in files}
pathdf=co.Counter(w for p in files for w in set(tok(pathtext[p])))
N=len(files)
def lexical(query,s):
    q=set(tok(query)); ws=co.Counter(tok(s))
    if not q or not ws: return 0
    return sum((math.log(1+(N-pathdf[w]+.5)/(pathdf[w]+.5)))*min(ws[w],2)/2 for w in q & set(ws)) / (max(1,len(ws))**.30)
def names(p):
    return ' '.join(sym for _,sym in anchor(p)[:14])
symbols={p:names(p) for p in files if role(p)!='docs' and Path(p).suffix in {'.py','.ts','.tsx','.mjs','.js'}}
for card in folder_cards:
    card['symbol_examples']={p:anchor(p)[:3] for p in card['examples'] if symbols.get(p)}

modes=['Paths only','Existing CODE_MAP','Folder + symbols','Dependency communities','Capability atlas','Task recipes']
def make_text(p):
    c=cluster_for.get(p)
    pref=None
    if c:
        pref=' '.join(c['title'].split('/'))+' '+' '.join(Path(s).stem for s in c['hubs'] if s!=p)
    return [
      [],
      [(0.86,h) for h in hints[p]],
      [(0.70,symbols.get(p,''))],
      [(0.57,pref)] if pref else [],
      [(1.00,c['title']+' '+c['summary']) for c in cap_for.get(p,[])],
      [(1.12,c['title']+' '+c['summary']) for c in rec_for.get(p,[])],
    ]
texts={p:make_text(p) for p in files}
pools={'test':[p for p in files if role(p)=='test'],'source':[p for p in files if role(p)=='source']}
ranks=[]
for task in tasks:
    row=dict(**task,modes={})
    for k in ('source','test'):
        vals={}
        for p in pools[k]:
            base=lexical(task['question'],pathtext[p])
            vals[p]=[base+max((w*lexical(task['question'],s) for w,s in ext),default=0)
                     for ext in texts[p]]
        for i,m in enumerate(modes):
            full=[p for p in sorted(vals,key=lambda p:(-vals[p][i],p)) if vals[p][i]>0]
            best=next((idx+1 for idx,p in enumerate(full) if p in task[k]),None)
            row['modes'].setdefault(m,{})[k]=dict(rank=best,top=full[:5])
    ranks.append(row)
stats={}
for m in modes:
    sub={}
    for track in ('all','core','transfer'):
        rr=[r['modes'][m] for r in ranks if track=='all' or r['track']==track]
        found=lambda r,k: 0<(r[k]['rank'] or 0)<=5
        sub[track]=dict(n=len(rr),source5=sum(found(r,'source') for r in rr),test5=sum(found(r,'test') for r in rr),
                        both5=sum(found(r,'source') and found(r,'test') for r in rr),
                        first=sum(r['source']['rank']==1 for r in rr))
    stats[m]=sub
sample=[]
for c in capabilities:
    for p in c['source'][:3]+c['test'][:1]:
        a=anchor(p)
        sample.append(dict(capability=c['id'],path=p,line=a[0][0] if a else 1,symbol=a[0][1] if a else None))
cross=co.Counter(tuple(sorted((Path(a).parts[0],Path(b).parts[0]))) for a,b in directed if Path(a).parts[0]!=Path(b).parts[0])
# Actual import edges are not runtime contracts. Compare hand-curated groups' source paths only.
capgraph={}
for cap in capabilities:
    paths=set(cap['source'])
    co_nodes=co.Counter(cluster_for[p]['id'] if p in cluster_for else 'not clustered' for p in sorted(paths))
    capgraph[cap['id']]=dict(cluster_spread=dict(co_nodes),within_group_edges=sum(a in paths and b in paths for a,b in directed))
result=dict(revision=rev,tracked=len(tracked),ranked=len(files),graph_files=len(all_resolved),graph_nodes=len(graph['nodes']),graph_edges=len(graph['edges']),
            file_edges=len(directed),graph_isolates=len(isolates),clusters=clusters_,capabilities=capabilities,recipes=recipes,
            folders=folder_cards,stats=stats,ranks=ranks,anchors=sample,cap_graph=capgraph,
            cross_root_edges=[dict(a=a,b=b,count=cnt) for (a,b),cnt in sorted(cross.items(),key=lambda it:(-it[1],it[0]))],
            cap_unique=len(cap_for),recipe_unique=len(rec_for),cap_overlaps={p:[c['id'] for c in cs] for p,cs in cap_for.items() if len(cs)>1},
            unmapped_examples=[p for p in files if p not in cap_for and p not in rec_for and role(p)=='source'][:30])
(OUT/'atlas-results.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:result[k] for k in ('tracked','ranked','graph_files','graph_nodes','graph_edges','file_edges','graph_isolates','cap_unique','recipe_unique','cross_root_edges','cap_graph','stats')},indent=2))
