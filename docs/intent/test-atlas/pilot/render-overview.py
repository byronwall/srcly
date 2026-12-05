"""Render two hand-authored overview cards with the same visual conventions."""
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAPS = {
    "srcly": {
        "name": "Srcly",
        "subtitle": "Start by behavior. Follow a test to its real and substituted seams.",
        "rows": [
            ("Historical source", "Exact revision via local Git", "Browser: real first, then 404 stub", "Line numbering, not revision", "S1 • S2", "S3", "S6"),
            ("Data Flow", "Named stale reply via fake child", "Real engine dev smoke / browser", "Engine inside installed wheel", "S7 • S8", "S9 • S10 • S16", "S14"),
            ("Guardrails", "Committed schema and client types", "Client reads server reply fixtures", "Base vs head analysis outcomes", "S11", "S12 • S13", "S15"),
        ],
        "lanes": "PR: build incl. wheel · Playwright browser · survey   |   Main: survey variant",
        "limit": "Opening the right revision and refusing a fallback are different assertions.",
    },
    "draftably": {
        "name": "Draftably",
        "subtitle": "Start by behavior. Follow the checks from source through browser and package.",
        "rows": [
            ("Theme behavior", "Contrast and no movement", "Dark SVG contrast on examples", "Built host switches scheme", "D1 • D2", "D3", "D4"),
            ("Edit and save", "DSL examples compile", "Simulated edit → source → redraw", "Scene and export agree", "D8", "D6", "D7"),
            ("Consumption", "Mount rejection with stub", "Fresh archive: Node and types", "Packed docs-host consumers", "D5", "D9 • D13", "D10"),
        ],
        "lanes": "PR: source + Vitest   |   Nightly: engines, edit matrix, browser, packages   |   Release: candidate checks",
        "limit": "A real browser, a real packaged artifact, and a deployed service are distinct boundaries.",
    },
}

def draw(d):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 550" role="img" aria-labelledby="title desc">',
           f'<title id="title">{d["name"]} test overview</title>', f'<desc id="desc">{escape(d["subtitle"])}</desc>',
           '<rect width="1080" height="550" rx="14" fill="#f4f6f4"/>']
    def text(x,y,s,n=18,fill="#1c2d36",weight=400):
        out.append(f'<text x="{x}" y="{y}" font-family="system-ui,sans-serif" font-size="{n}" font-weight="{weight}" fill="{fill}">{escape(s)}</text>')
    text(32,45,"TEST ATLAS   /   MANUAL PILOT",14,"#376d68",700)
    text(32,93,d["name"],39,weight=700)
    text(32,126,d["subtitle"],19)
    columns = (214, 497, 780)
    for x,s in zip(columns, ("A WITNESS", "ANOTHER BOUNDARY", "SEPARATE EVIDENCE")):
        text(x,174,s,14,"#52616a",650)
    for i,(name,*cells) in enumerate(d["rows"]):
        y = 194+i*81
        out.append(f'<rect x="30" y="{y}" width="1020" height="66" rx="6" fill="#fff"/>')
        text(46,y+28,name,18,weight=650)
        for j,x in enumerate(columns):
            out.append(f'<path d="M{x-12} {y+12}v42" stroke="#d2dbd5"/>')
            text(x,y+27,cells[j],16)
            text(x,y+50,cells[j+3],15,"#26665f",650)
    text(32,466,d["lanes"],16,"#184a46",650)
    text(32,510,d["limit"],18)
    out.append('</svg>')
    return "\n".join(out)+"\n"

if __name__ == "__main__":
    for slug, data in MAPS.items():
        (ROOT / f"{slug}-overview.svg").write_text(draw(data))
