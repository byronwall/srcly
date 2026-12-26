"""The TS gate table (``typescript.GATED``) answers to TypeScript itself, not to memory.

``fixtures/ts_gates/probe.cjs`` compiles a corpus with every boolean option off, then with each option on, using
the TypeScript srcly ships. A code that appears only with an option on is either gated by it here, or only fires
more often with it (``FIRES_MORE``: still on without it, so a 0 there is a real 0). A new option or unused-code in
a TypeScript upgrade fails here until someone sorts it.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from app.services.dataflow.availability import locate_node
from app.services.findings import typescript

PROBE = Path(__file__).parent / "fixtures" / "ts_gates" / "probe.cjs"

# Options that make a code that runs anyway fire more often: the code is still measured with them off.
FIRES_MORE = {
    "strictFunctionTypes": {"TS2322"},
    "strictBindCallApply": {"TS2345"},
    "useUnknownInCatchVariables": {"TS2339", "TS18046"},
    "noUncheckedSideEffectImports": {"TS2307"},
}
# "Type Checking" options that gate no code of their own: they change types, so existing codes fire more or less.
NO_CODE = {"strict", "strictBuiltinIteratorReturn", "alwaysStrict", "noUncheckedIndexedAccess", *FIRES_MORE}
# Options the probe turns on together with another (strictPropertyInitialization needs strictNullChecks).
# verbatimModuleSyntax implies isolatedModules, as ``tsc_scopes`` reads it.
WITH = {"strictPropertyInitialization": {"strictNullChecks"}, "exactOptionalPropertyTypes": {"strictNullChecks"},
        "verbatimModuleSyntax": {"isolatedModules"},
        "strict": {"noImplicitAny", "strictNullChecks", "strictPropertyInitialization", "noImplicitThis", "useUnknownInCatchVariables",
                   "strictFunctionTypes", "strictBindCallApply"}}
# Deprecated options: setting one is itself an error (TS5102), not a gate.
DEPRECATED = {"noImplicitUseStrict", "suppressExcessPropertyErrors", "suppressImplicitAnyIndexErrors", "noStrictGenericChecks",
              "preserveValueImports", "keyofStringsOnly"}
# Reported though TypeScript marks it "unnecessary": with every option off the corpus still gets it.
ALWAYS = {"TS2695"}


@pytest.fixture(scope="module")
def probe() -> dict:
    node, ts = locate_node(), typescript._shipped_typescript()
    if node is None or ts is None:
        pytest.skip("needs Node and srcly's bundled TypeScript")
    out = subprocess.run([node, str(PROBE), str(ts)], capture_output=True, text=True, timeout=120, check=True)
    return json.loads(out.stdout)


def gated() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for option, _, codes in typescript.GATED:
        out.setdefault(option, set()).update(codes)
    out.setdefault("noUnusedLocals", set()).update(typescript.EITHER_UNUSED)
    out.setdefault("noUnusedParameters", set()).update(typescript.EITHER_UNUSED)
    return out


def test_each_code_an_option_turns_on_is_gated_by_it(probe):
    gates = gated()
    wrong = {}
    for option, found in probe["result"].items():
        if option in DEPRECATED:
            continue
        added = {a.split("@")[0] for a in found["added"]}
        allowed = set().union(*(gates.get(o, set()) | FIRES_MORE.get(o, set()) for o in {option, *WITH.get(option, ())}))
        if added - allowed:
            wrong[option] = sorted(added - allowed)
    assert wrong == {}, f"codes an option turns on that GATED misses (add them, or to FIRES_MORE if they run anyway): {wrong}"


def test_each_gated_code_the_corpus_reaches_is_off_without_its_option(probe):
    baseline = set(probe["baseline"])
    assert not baseline & set().union(*gated().values()), "a gated code fired with every option off"


def test_every_type_checking_option_and_unused_code_is_sorted(probe):
    sorted_options = set(gated()) | NO_CODE
    assert set(probe["typeChecking"]) - sorted_options == set()
    assert set(probe["unnecessary"]) - set().union(*gated().values()) - ALWAYS == set()
    assert set(probe["baseline"]) >= ALWAYS


def test_the_syntax_codes_are_the_ones_the_parser_reports():
    """#1201: a new parser code in a TypeScript upgrade, or one the checker starts to report too, fails here."""
    script = typescript._shipped_typescript()
    if script is None:
        pytest.skip("needs srcly's bundled TypeScript")
    text = script.read_text(encoding="utf-8")
    # The bundle writes 17000 as 17e3.
    code = {name: int(float(n)) for name, n in re.findall(r"(\w+): diag\(\s*([\de]+),", text)}
    # A name read as `Diagnostics.x.code` is compared with, not reported.
    uses = lambda part: {f"TS{code[n]}" for n in re.findall(r"\bDiagnostics\.(\w+)\b(?!\.code)", part) if n in code}  # noqa: E731
    at = [text.index(m) for m in (
        "\nfunction createScanner(", "  function scanEscapeSequence(", "  function peekUnicodeEscape(", "let regExpFlags = 0",
        "function reScanTemplateToken(", "\nfunction codePointAt(", "\nvar Parser;", "let JSDocParser;", "\nvar IncrementalParser;")]
    assert at == sorted(at)
    scanner, escapes, after, regexp, rescan, end, parser, jsdoc, incremental = at
    # The scanner reads a regular expression's own syntax for the checker only, and an escape for both.
    parses = uses(text[scanner:regexp] + text[rescan:end] + text[parser:jsdoc])
    checks = uses(text[:scanner] + text[escapes:after] + text[regexp:rescan] + text[end:parser] + text[incremental:])
    regexp_only = {"TS1535", "TS1536", "TS1537", "TS1538"}
    assert set(typescript.SYNTAX_CODES) == parses - checks
    assert set(typescript.SYNTAX_PARTLY) == (parses & checks) - regexp_only
    plain_js = re.search(r"\nvar plainJSErrors = .*?\]\)", text, re.S)
    assert set(typescript.PLAIN_JS_CODES) == {f"TS{code[n]}" for n in re.findall(r"Diagnostics\.(\w+)\.code", plain_js[0])}
