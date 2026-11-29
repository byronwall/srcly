from pathlib import Path
import html,json,sys
from urllib.parse import quote
e=html.escape
out=Path(sys.argv[1])
a=json.loads((out/'atlas-results.json').read_text())
d=json.loads((out/'drift-results.json').read_text())
base='https://github.com/byronwall/srcly/blob/'+a['revision']+'/'
def link(p,line=None):
    dest=base+quote(p,safe='/')+(f'#L{line}' if line else '')
    return f'<a href="{e(dest)}"><code>{e(p)}</code></a>'
def content_links(paths):
    return '<ul class="paths">'+''.join('<li>'+link(p)+'</li>' for p in paths)+'</ul>'
def card(title,summary,body='',tag=''):
    return f'<details class="card filterable"><summary><span>{e(title)}</span><small>{e(tag)}</small></summary><div class="inside"><p>{e(summary)}</p>{body}</div></details>'
options=[
    ('Capabilities','What is this repo for?','Overlapping, human-reviewed groupings from entry point through tests. The 13 cards cover selected paths, not the whole repo.'),
    ('Recipes','How do I make this change?','Eight concise change guides. Commands run from server/ for uv or engine/ for pnpm. Four transfer questions have no dedicated recipe.'),
    ('Folders','Where is the thing named X?','Deterministic directory index grouped at up to three levels, with file and symbol cues. Broad coverage; no inferred ownership.'),
    ('Imports','What is structurally coupled?','Communities from Srcly’s actual resolved internal edges. Hubs are the highest within-group degree, not recommended entry points.'),
    ('Evidence','How well did it work?','Run receipts, scores per prompt, and deliberate drift tests on disposable Git worktrees.')
]
nav=''.join(f'<a href="#{id.lower()}">{id}</a>' for id,_,_ in options)
sections={}
sections['Capabilities']=''.join(card(c['title'],c['summary'],
  '<h4>Implementation</h4>'+content_links(c['source'])+'<h4>Verification</h4>'+content_links(c['test'])+
  '<h4>Read more</h4>'+content_links(c['docs']),f"{len(c['source'])} code · {len(c['test'])} checks") for c in a['capabilities'])
sections['Recipes']=''.join(card(c['title'],c['summary'],'<h4>Start here</h4>'+content_links(c['source'])+'<h4>Proof</h4>'+content_links(c['test'])+
  '<pre>'+e(c['command'])+'</pre>','Recipe') for c in a['recipes'])
def folder_symbols(card):
    return ''.join('<p><b>'+e(Path(path).name)+'</b> · '+', '.join(
      '<a href="'+e(base+quote(path,safe='/')+'#L'+str(line))+'">'+e(name)+'</a>' for line,name in names)+'</p>'
      for path,names in card.get('symbol_examples',{}).items())
sections['Folders']=''.join(card(c['id'],'Tracked paths; examples are ordered by docs first and then import degree.',
  '<h4>Prominent files</h4>'+content_links(c['examples'])+folder_symbols(c)+'<h4>All paths</h4>'+content_links(c['paths']),f"{c['count']} paths") for c in a['folders'])
sections['Imports']=''.join(card(f"{c['id'].upper()} · {c['title']}",
    'Largest path families: '+', '.join(f'{p} ({n})' for p,n in c['families'])+
    f". Leading family: {c['purity']}%.",
    '<h4>Within-group hubs</h4>'+content_links(c['hubs'])+'<h4>Members</h4>'+content_links(c['paths']),f"{c['size']} files")
    for c in a['clusters'])
table='<div class="table-wrap"><table><thead><tr><th>View</th><th>Both top 5</th><th>Code top 5</th><th>Test top 5</th><th>Core</th><th>Transfer</th></tr></thead><tbody>'
for name,s in a['stats'].items():
    x=s['all']
    table+=f"<tr><th>{e(name)}</th><td><b>{x['both5']}/12</b></td><td>{x['source5']}/12</td><td>{x['test5']}/12</td><td>{s['core']['both5']}/8</td><td>{s['transfer']['both5']}/4</td></tr>"
table+='</tbody></table></div>'
rows=''
for r in a['ranks']:
    parts=''
    for m,rr in r['modes'].items():
        code,test=rr['source'],rr['test']
        parts+=f"<details class='rank'><summary>{e(m)} <small>code {code['rank'] or '—'} · test {test['rank'] or '—'}</small></summary><h4>Top five code</h4>{content_links(code['top'])}<h4>Top five tests</h4>{content_links(test['top'])}</details>"
    rows+=card(r['id']+' · '+r['question'],'Accepted code and test files are listed first; each candidate list is in retrieval order.',
      '<h4>Accepted code</h4>'+content_links(r['source'])+'<h4>Accepted tests</h4>'+content_links(r['test'])+parts,r['track'])
drift=''.join(card(r['case'],r['limitation'] or 'Matched the expected signal.',
    '<pre>'+e('\n'.join(r['changes']))+'</pre><ul>'+''.join('<li>'+e(x['group']+': '+x['action']+((' → '+x['replacement']) if x['replacement'] else ''))+'</li>' for x in r['alerts'])+'</ul>',
    'Control' if r['limitation'] else 'Expected result') for r in d)
sections['Evidence']=table+'''<p><strong>How to read the scores:</strong> one deterministic lexical finder ranks paths and a separate test list; a hit means an accepted file appeared among the first five in each list. The same author made the atlas and adjudicated the prompts. These are small, unblinded retrieval results, not measured human/agent speed or completed edits. Existing CODE_MAP baseline indexes its table rows with full repository paths, not a free-form read of the whole document.</p>
<p><strong>Real code checks:</strong> selected suites: 41 client and 26 engine tests passed. Python: 110 passed, one failed because the sandbox fixture produced a different path prefix than the test expected. The repository was unchanged. These tests validate code evidence, not the accuracy of the navigation benchmark.</p>
<h3>Where the atlas missed</h3><p>The Git time-window task found <code>window.py</code> at 4, but the right test only at 15. The focused recipe ranked them 2 and 1. Broad grouping needs a small “how to prove it” entry for specific questions.</p>
<h3>Task-by-task receipts</h3>'''+rows+'<h3>Revision drift</h3>'+drift
html='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Srcly navigation atlas lab</title>
<style>
:root{color-scheme:light;--paper:#f8f9f7;--ink:#172a29;--muted:#4c6562;--line:#d7e0dc;--accent:#155746}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,sans-serif}main{max-width:1060px;margin:auto;padding:36px clamp(16px,4vw,52px) 72px}header{border-bottom:1px solid var(--line);padding-bottom:24px}h1{font-size:clamp(34px,7vw,70px);letter-spacing:-.065em;line-height:1.02;margin:16px 0}h2{font-size:clamp(25px,4vw,39px);letter-spacing:-.04em;line-height:1.15;margin-bottom:8px}h3{margin-top:32px}h4{margin:12px 0 4px}.tag{color:var(--accent);font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:.13em}.sub{max-width:66ch;color:var(--muted)}nav{display:flex;flex-wrap:wrap;gap:8px;margin:17px 0}nav a{padding:6px 11px;background:white;border:1px solid var(--line);border-radius:20px;text-decoration:none;font-weight:650}a{color:var(--accent);text-underline-offset:.15em}a:hover{text-decoration-thickness:2px}input{padding:10px 12px;width:min(100%,470px);border:1px solid #b8cbc1;background:white;border-radius:7px;font:inherit}section{margin:38px 0;scroll-margin-top:16px}details.card{border:1px solid var(--line);background:white;border-radius:9px;margin:7px 0}details summary{padding:10px 14px;cursor:pointer;font-weight:700;overflow-wrap:anywhere}small{color:var(--muted);font-size:.78em;margin-left:8px;font-weight:550;display:inline-block}.inside{padding:0 14px 13px}.inside>p{margin-top:0;color:var(--muted)}code{font-size:.84em;overflow-wrap:anywhere}pre{white-space:pre-wrap;background:#edf1ed;border-radius:6px;padding:10px;font-size:.88em}.paths{padding-left:18px;margin:4px 0 9px}.table-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:8px}table{width:100%;border-collapse:collapse;background:white;white-space:nowrap}td,th{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left}thead{background:#e6eeea}tr:last-child td,tr:last-child th{border-bottom:0}.rank{border-top:1px solid var(--line)}.rank summary{padding-left:0}footer{border-top:1px solid var(--line);padding-top:14px}.filterable[hidden]{display:none}
</style></head><body><main>'''
html+=f'''<header><div class="tag">SRC / LY · Repository study · 01</div><h1>Four maps of one repo</h1><p class="sub">A runnable comparison of raw structure, import communities, curated capabilities, and change recipes. <b>Start with Capabilities. Use Recipes for repeat work.</b></p>
<p class="sub">{a['tracked']:,} tracked paths · {a['graph_files']:,} graph files · {len(a['capabilities'])} curated capabilities · {len(a['recipes'])} recipes · main <a href="https://github.com/byronwall/srcly/commit/{a['revision']}"><code>{a['revision'][:7]}</code></a></p>
<nav aria-label="Map sections">{nav}</nav><label for="q">Filter cards by topic or path</label><br><input id="q" type="search" placeholder="Try worktree, route-path, or metric" autocomplete="off"><p id="result-count" class="sub" aria-live="polite" hidden></p></header>'''
for heading,title,description in options:
    html+=f'<section id="{heading.lower()}"><div class="tag">{heading}</div><h2>{e(title)}</h2><p class="sub">{e(description)}</p>{sections[heading]}</section>'
html+=r'''<footer>Sources are pinned to the original checkout. This is a static research prototype, not a change to Srcly.</footer></main>
<script>const q=document.querySelector('#q'), msg=document.querySelector('#result-count'), cards=[...document.querySelectorAll('.filterable')];q.addEventListener('input',()=>{const terms=q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);let displayed=0;for(const el of cards){const s=el.textContent.toLowerCase();el.hidden=terms.some(t=>!s.includes(t));if(!el.hidden)displayed++}msg.hidden=terms.length===0;msg.textContent=displayed+' matching cards'});</script></body></html>'''
(out/'Srcly-navigation-atlas.html').write_text(html)
