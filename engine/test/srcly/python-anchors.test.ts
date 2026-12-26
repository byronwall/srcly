import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { AnchorGraphResult, AnchorNode } from "../../src/srcly/contracts/anchor-graph";
import { anchorGraphOp } from "../../src/srcly/ops/anchor-graph";
import type { PythonTier1 } from "../../src/srcly/python/session";
import { createEngineSession } from "../../src/srcly/session";
import { engineRoot } from "./engine-process";
import { pythonForTests } from "./python-env";

const example = path.join(engineRoot, "examples/python-anchors");
const python = pythonForTests();

const boxes = (graph: AnchorGraphResult, kind?: AnchorNode["kind"]) => graph.nodes.filter((node) => node.kind !== "scope" && node.kind !== "anchor" && (!kind || node.kind === kind));

/** The span of `text` on the first line of `file` that contains `marker`. */
function at(file: string, text: string, marker: string) {
  const lines = fs.readFileSync(path.join(example, file), "utf8").split("\n");
  const index = lines.findIndex((line) => line.includes(marker));
  if (index < 0) throw new Error(`${marker} is not in ${file}`);
  const column = lines[index].indexOf(text) + 1;
  return { file, text, span: { startLine: index + 1, startColumn: column, endLine: index + 1, endColumn: column + text.length } };
}

/** Every top-level and nested `def` / `class` line, as the import graph and the survey name them. */
function definitions(file: string) {
  return fs.readFileSync(path.join(example, file), "utf8").split("\n").flatMap((text, index) => {
    const match = /^\s*(?:async\s+)?(?:def|class)\s+(\w+)/.exec(text);
    return match ? [{ file, name: match[1], line: index + 1 }] : [];
  });
}

describe.skipIf(!python.python)(`Python anchors by name (${python.reason})`, () => {
  const session = createEngineSession({ root: example, source: example, tsconfig: null, typescriptFrom: engineRoot, language: "python", python: python.python });
  const anchor = (file: string, name: string, line: number) => anchorGraphOp(session, { file, name, line, direction: "both" });

  it("anchors every def and class by name, whatever its shape", () => {
    const all = ["app/deps.py", "app/models.py", "app/service.py", "app/identity.py", "app/schemas.py"].flatMap(definitions);
    expect(all.map((item) => item.name)).toEqual(expect.arrayContaining(["get_ledger", "parse_count", "load_count", "made_in_loop", "Order", "Ledger", "__init__", "Unused"]));
    for (const item of all) {
      const graph = anchor(item.file, item.name, item.line);
      expect(graph.anchor.kind, `${item.name} on line ${item.line}`).toMatch(/^(FunctionDef|ClassDef)$/);
      expect(graph.nodes.find((node) => node.kind === "anchor")?.elementKind, item.name).toBe("function-entry");
    }
  }, 120_000);

  it("reads a file with Python 3.14's unparenthesized except, typed by the checker", () => {
    const tier1 = session.tier1() as PythonTier1;
    expect(tier1.facts.fileGaps.map((gap) => gap.file)).toEqual(["app/broken.py"]);
    const deps = tier1.facts.expressions["app/deps.py"];
    // mypy checked the same rewritten text: the call inside the try has its checked type.
    expect(deps.find((entry) => entry.t === "int(text)")).toMatchObject({ ty: "int", ts: "mypy" });
    // Columns before the rewritten parenthesis are the file's own.
    expect(deps.find((entry) => entry.k === "FunctionDef" && entry.n === "parse_count")?.s).toEqual([13, 5, 13, 16]);
    // A string that looks like the clause is left alone.
    expect(deps.find((entry) => entry.t.startsWith("f\"{kind}"))).toBeUndefined();
    expect(fs.readFileSync(path.join(example, "app/deps.py"), "utf8")).toContain('message = "except ValueError, TypeError:"');
  });

  it("lets a `def` inside a method read the method's own names", () => {
    // `create` closes over `cleaned`, a local of the method `make`, not of the class body.
    const graph = anchorGraphOp(session, { ...at("app/closures.py", "cleaned", "        cleaned = url.strip()"), direction: "forward" });
    expect(boxes(graph).some((node) => node.label === "text" && node.elementKind === "parameter")).toBe(true);
    expect(boxes(graph, "boundary").map((node) => node.reason)).toEqual(["unproven-handoff"]);
  });

  it("binds a queued Celery task's parameters at each `delay`, `apply_async` and signature (`s`) call", () => {
    // `consume.delay(name, …)` and `consume.apply_async(kwargs={"path": source})` both bind `path`.
    const callers = anchorGraphOp(session, { file: "app/tasks.py", name: "path", line: 5, direction: "backward" });
    expect(boxes(callers, "value").filter((node) => node.elementKind === "parameter" && node.side === "up").map((node) => node.label).sort()).toEqual(["name", "scan", "source"]);
    // Forward, the queued value enters the task's body; the call's result is the task's handle, so `handle.id` never carries it.
    const queued = anchorGraphOp(session, { file: "app/tasks.py", name: "name", line: 9, direction: "forward" });
    expect(boxes(queued).some((node) => node.label === "path.upper(…)")).toBe(true);
    expect(boxes(queued).some((node) => node.line === 11)).toBe(false);
  });

  it("stops at a callback's return: the nested function is handed on as a value, so where its result goes is not proven", () => {
    // `clean` reaches `return finish(clean)` inside `create`, which `run(create)` calls through its parameter.
    const graph = anchorGraphOp(session, { ...at("app/closures.py", "clean", "    clean = url.strip()"), direction: "forward" });
    expect(graph.outcome).toBe("partial");
    expect(boxes(graph, "boundary").map((node) => [node.line, node.reason])).toEqual([[21, "unproven-handoff"]]);
    expect(boxes(graph, "terminal")).toEqual([]);
  });

  it("walks a method's body from its inputs, never from its receiver", () => {
    // `scaled(self, factor)` returns `self.quantity * factor`: `factor` is walked to the return, `self` is what it is called on.
    const graph = anchorGraphOp(session, { file: "app/models.py", name: "scaled", line: 8, direction: "forward" });
    const params = boxes(graph).filter((node) => node.elementKind === "parameter" && node.file === "app/models.py").map((node) => node.label);
    expect(params).toEqual(["factor"]);
  });

  it("anchors a class: its constructor calls are where it is used, and instances flow on from them", () => {
    const graph = anchor("app/models.py", "Order", 4);
    expect(graph.anchor).toMatchObject({ kind: "ClassDef", text: "Order", typeText: "type[Order]" });
    expect(graph.nodes.find((node) => node.kind === "anchor")).toMatchObject({ detail: "class", elementKind: "function-entry" });
    const uses = boxes(graph).filter((node) => node.note === "called here");
    expect(uses.map((node) => `${node.label} ${node.file}:${node.line}`).sort()).toEqual(["Order(…) app/service.py:15", "Order(…) app/service.py:5"]);
    // The instance is returned from `place`, which nothing calls: it leaves the program there.
    expect(graph.terminals.map((terminal) => terminal.label)).toContain("return order");
  });

  it("takes a class's inputs from its fields or its constructor, never another method's parameters", () => {
    // Order's first method is `scaled(factor)`; Ledger's is `describe(prefix)`, before `__init__(self, owner)`.
    for (const [name, line, method, inputs] of [["Order", 4, "factor", ["name", "quantity"]], ["Ledger", 12, "prefix", ["owner"]]] as const) {
      const graph = anchor("app/models.py", name, line);
      expect(boxes(graph).map((node) => node.label), name).not.toContain(method);
      expect(boxes(graph).filter((node) => node.elementKind === "parameter" && node.file === "app/models.py").map((node) => node.label).sort(), name).toEqual([...inputs]);
    }
    // `__init__` anchored by name keeps its own parameter.
    expect(boxes(anchor("app/models.py", "__init__", 16)).filter((node) => node.elementKind === "parameter" && node.file === "app/models.py").map((node) => node.label)).toEqual(["owner"]);
  });

  it("traces a model's fields up to the constructor arguments that set them", () => {
    const graph = anchor("app/schemas.py", "ItemCreate", 8);
    const title = boxes(graph).find((node) => node.elementKind === "parameter" && node.label === "title")!;
    expect(title).toMatchObject({ side: "up", line: 9 });
    // `build(title)` passes its own `title` as `ItemCreate(title=title)`: the walk up reaches build's parameter.
    expect(boxes(graph).filter((node) => node.side === "up" && node.elementKind === "parameter" && node.line === 31).map((node) => node.label)).toContain("title");
    // A dataclass binds positional arguments in declared order.
    const point = anchor("app/schemas.py", "Point", 18);
    expect(boxes(point).filter((node) => node.side === "up" && node.elementKind === "parameter" && node.line === 35).map((node) => node.label)).toContain("a");
  });

  it("counts a parameter annotated with a class as a use of it, one box per file", () => {
    const graph = anchor("app/schemas.py", "ItemCreate", 8);
    const uses = boxes(graph).filter((node) => node.side === "down" && /^(annotated with it|called here)/.test(node.note ?? ""));
    // Annotated uses fold by file: `create` (line 23) stands for `only_annotated` (39) too, and the other file keeps its own box.
    expect(uses.map((node) => `${node.file}:${node.note}:${node.label}@${node.line}`).sort()).toEqual([
      "app/consumers.py:annotated with it:item@6",
      "app/schemas.py:annotated with it, and 1 more in this file:item@23",
      "app/schemas.py:called here:ItemCreate(…)@32",
    ]);
    expect(graph.outcome).not.toBe("unsupported");
    // `describe(other: Other)` is no use of ItemCreate.
    expect(boxes(graph).some((node) => node.line === 27)).toBe(false);
  });

  it("takes fields declared by assigning a field instance (Django), set by the constructor or a manager's create", () => {
    const graph = anchor("app/orm.py", "Article", 8);
    const up = boxes(graph, "value").filter((node) => node.side === "up" && node.elementKind === "parameter");
    // `status = "draft"` is no field instance, and `Meta`'s `ordering` belongs to Meta.
    expect(up.filter((node) => node.line === 9 || node.line === 10 || node.line === 11 || node.line === 14).map((node) => node.label).sort()).toEqual(["body", "title"]);
    // `publish(title)` passes `Article(title=title)`, `store(body)` passes `Article.objects.create(body=body)`.
    expect(up.filter((node) => node.line === 24 || node.line === 28).map((node) => node.label).sort()).toEqual(["body", "title"]);
    const uses = boxes(graph).filter((node) => node.side === "down" && node.note).map((node) => `${node.note}@${node.line}`);
    expect(uses).toEqual(expect.arrayContaining(["called here@25", "annotated with it@32"]));
    const facts = (session.tier1() as PythonTier1).facts;
    const reads = facts.relations
      .filter((relation) => relation.k === "carrier" && facts.elements[relation.b].k === "field-read" && facts.elements[relation.a].k === "parameter")
      .map((relation) => `${facts.elements[relation.a].l}@${facts.elements[relation.a].s[0]} → ${facts.elements[relation.b].l}`);
    expect(reads).toContain("title@9 → article.title");
  });

  it("begins a value at a constant, an empty collection or a module outside the program", () => {
    const up = (text: string, marker: string) => anchorGraphOp(session, { ...at("app/ends.py", text, marker), direction: "backward" });
    for (const [text, marker] of [["CONFIG[\"a\"]", "return CONFIG[\"a\"]"], ["os.sep", "return os.sep"]]) {
      const graph = up(text, marker);
      expect(boxes(graph, "frontier").map((node) => node.reason), text).toEqual([]);
      expect(graph.outcome, text).toBe("ok");
    }
    // Two reads of one dict share its receiver, never each other: `CONFIG["a"]` does not reach `CONFIG["b"]`'s return.
    const down = anchorGraphOp(session, { ...at("app/ends.py", "CONFIG[\"a\"]", "return CONFIG[\"a\"]"), direction: "forward" });
    expect(boxes(down).some((node) => node.line === 15)).toBe(false);
  });

  it("ends a value at a statement that drops its result, and at an attribute write", () => {
    const graph = anchorGraphOp(session, { ...at("app/ends.py", "text", "def remember"), direction: "forward" });
    expect(boxes(graph).filter((node) => node.side === "down" && node.note?.startsWith("ends here")).map((node) => `${node.note}@${node.line}`).sort())
      .toEqual(["ends here · its result is not used@36", "ends here · written, not read@30"]);
    expect(boxes(graph, "frontier").map((node) => node.reason)).not.toContain("untraced");
  });

  it("ends a raised value at the `raise`, and carries a value that is returned", () => {
    const graph = anchorGraphOp(session, { ...at("app/ends.py", "text", "def check"), direction: "forward" });
    expect(boxes(graph, "terminal").map((node) => `${node.note ?? node.elementKind}@${node.line}`).sort()).toEqual(["ends here · decides a branch@44", "ends here · thrown@45", "return@46"]);
    expect(boxes(graph, "frontier")).toEqual([]);
  });

  it("reads a settings model's fields from the environment, and no other model's", () => {
    const up = (text: string, marker: string) => anchorGraphOp(session, { ...at("app/settings.py", text, marker), direction: "backward" }).origins.map((origin) => origin.label);
    expect(up("settings.SECRET_KEY", "return settings.SECRET_KEY")).toEqual(["environment SECRET_KEY"]);
    expect(up("p.SECRET_KEY", "return p.SECRET_KEY")).toEqual([]);
  });

  it("binds a constructor's keywords to its own __init__, not to same-named class fields", () => {
    const graph = anchor("app/orm.py", "Draft", 17);
    expect(boxes(graph).filter((node) => node.side === "up" && node.elementKind === "parameter" && node.file === "app/orm.py" && node.line < 24).map((node) => node.label)).toEqual(["heading"]);
  });

  it("relates a field read to the field of its receiver's class, never a same-named field elsewhere", () => {
    const facts = (session.tier1() as PythonTier1).facts;
    const reads = facts.relations
      .filter((relation) => relation.k === "carrier" && facts.elements[relation.b].k === "field-read" && facts.elements[relation.a].k === "parameter")
      .map((relation) => `${facts.elements[relation.a].l}@${facts.elements[relation.a].s[0]} → ${facts.elements[relation.b].l}${relation.st ? ` (${relation.st})` : ""}`);
    // ItemCreate.title (line 9) and Other.title (line 14) share a name; each reaches only its own class's reads.
    expect(reads).toEqual(expect.arrayContaining(["title@9 → item.title (partial)", "title@14 → other.title (partial)", "size@10 → item.size (partial)"]));
    expect(reads).not.toContain("title@9 → other.title (partial)");
    expect(reads).not.toContain("title@14 → item.title (partial)");
  });

  it("relates each constructor call to its class, and nothing else", () => {
    const graph = anchor("app/models.py", "Ledger", 12);
    const uses = boxes(graph).filter((node) => node.note === "called here");
    expect(uses.map((node) => `${node.file}:${node.line}`).sort()).toEqual(["app/deps.py:8", "app/service.py:10"]);
    expect(boxes(anchor("app/models.py", "Unused", 20)).filter((node) => node.note === "called here")).toEqual([]);
  });

  it("anchors a generator and a decorated def from the rewritten file", () => {
    const parse = anchor("app/deps.py", "parse_count", 13);
    expect(parse.anchor).toMatchObject({ kind: "FunctionDef", text: "parse_count" });
    // `load_count` is its one caller.
    expect(boxes(parse).filter((node) => node.note === "called here").map((node) => `${node.file}:${node.line}`)).toEqual(["app/deps.py:21"]);
    expect(anchor("app/deps.py", "get_ledger", 7).anchor).toMatchObject({ kind: "FunctionDef", text: "get_ledger" });
  });

  it("keeps two calls of one helper apart: each argument reaches its own call's print (T13)", () => {
    const first = anchorGraphOp(session, { ...at("app/identity.py", "first", "def shout_both"), direction: "forward" });
    expect(first.outcome).toBe("ok");
    expect(boxes(first, "terminal").map((node) => node.line)).toEqual([14]);
    expect(boxes(first, "boundary")).toEqual([]);
    expect(first.nodes.some((node) => node.line === 15 && node.kind !== "scope")).toBe(false);
    const second = anchorGraphOp(session, { ...at("app/identity.py", "second", "def shout_both"), direction: "forward" });
    expect(boxes(second, "terminal").map((node) => node.line)).toEqual([15]);
    expect(second.nodes.some((node) => node.line === 14 && node.kind !== "scope")).toBe(false);
  });

  it("records a call's arguments only where the callee returns a value to it", () => {
    const facts = (session.tier1() as PythonTier1).facts;
    const args = facts.relations.filter((relation) => relation.k === "argument").map((relation) => `${facts.elements[relation.a].l}@${facts.elements[relation.a].s[0]} → ${facts.elements[relation.b].l}`);
    expect(args).toEqual(expect.arrayContaining(["first@14 → ident(…)", "second@15 → ident(…)", "first@19 → pick(…)", "second@19 → pick(…)"]));
    // `Ledger.__init__` returns nothing, so its constructor's argument binds `owner` and is no argument of a result.
    expect(args.filter((item) => item.includes("Ledger"))).toEqual([]);
  });

  it("never lets an argument the callee does not return reach that call's result (T13)", () => {
    // `first` is pick's `a` at line 19, which pick never returns, and its `b` at line 20, which it does.
    const graph = anchorGraphOp(session, { ...at("app/identity.py", "first", "def pick_twice"), direction: "forward" });
    expect(boxes(graph, "terminal").map((node) => node.line)).toEqual([20]);
    expect(boxes(graph, "boundary")).toEqual([]);
    expect(graph.nodes.some((node) => node.line === 19 && node.kind !== "scope")).toBe(false);
  });

  it("leaves a helper through every call when the walk starts inside it: each call site is a true destination", () => {
    const graph = anchorGraphOp(session, { ...at("app/identity.py", "value", "return value"), direction: "forward" });
    expect(boxes(graph, "boundary")).toEqual([]);
    expect([...new Set(boxes(graph).filter((node) => node.side === "down").map((node) => node.line))]).toEqual(expect.arrayContaining([14, 15]));
  });

  it("ends a value in place at a branch test, and names where a partial trace stops otherwise", () => {
    // `is_enabled(flag)` is only read by an `if`: the value ends there, deciding the branch.
    const graph = anchor("app/stops.py", "is_enabled", 5);
    expect(boxes(graph, "terminal").filter((node) => node.line === 10).map((node) => [node.label, node.note])).toEqual([["is_enabled(…)", "ends here · decides a branch"]]);
    expect(graph.outcome).toBe("partial");
    const stops = boxes(graph, "frontier");
    // Up, `configure(flag)` is never called, so nothing reaches its parameter.
    expect(stops.map((node) => [node.reason, node.label, node.line])).toEqual([["untraced", "flag", 9]]);
    expect(stops.every((node) => /^not traced further/.test(node.note ?? ""))).toBe(true);
    // Every partial in the fixture names a stop or an assumption.
    for (const item of ["app/deps.py", "app/models.py", "app/service.py", "app/identity.py", "app/stops.py", "app/schemas.py", "app/external.py", "app/web.py", "app/orm.py", "app/settings.py", "app/ends.py", "app/depends.py", "app/consumers.py"].flatMap(definitions)) {
      const traced = anchor(item.file, item.name, item.line);
      // A partial names a stop, or steps through an assumption that says so in its proof.
      const named = boxes(traced).some((node) => node.kind === "frontier" || node.kind === "boundary") || traced.edges.some((edge) => edge.proof.some((item) => item?.kind === "external-call"));
      if (traced.outcome === "partial") expect(named, `${item.name} on line ${item.line}`).toBe(true);
    }
  });

  it("says a def or class with nothing to trace has nothing to trace", () => {
    for (const [file, name, line] of [["app/stops.py", "migrate", 14], ["app/models.py", "Unused", 20]] as const) {
      const graph = anchor(file, name, line);
      expect([graph.outcome, graph.reason], name).toEqual(["unsupported", "nothing-to-trace"]);
    }
  });

  it("names no stop where every path lands", () => {
    // `default_order` builds its Order from literals and nothing calls it: the return leaves the program.
    const graph = anchor("app/service.py", "default_order", 14);
    expect(graph.outcome).toBe("ok");
    expect(boxes(graph, "frontier")).toEqual([]);
  });

  it("names a value handed to code outside the program as external code", () => {
    const graph = anchorGraphOp(session, { ...at("app/external.py", "payload", "def save"), direction: "forward" });
    expect(boxes(graph, "frontier").map((node) => [node.reason, node.label, node.line])).toEqual([["external-code", "json.dumps", 9]]);
    const appended = anchorGraphOp(session, { ...at("app/external.py", "item: str", "def remember"), direction: "forward" });
    expect(boxes(appended, "frontier").map((node) => [node.reason, node.label])).toEqual([["external-code", "items.append"]]);
    // An `await` whose result is dropped stops at the call it awaits; one whose result is used carries on.
    const awaited = anchorGraphOp(session, { ...at("app/external.py", "delay", "asyncio.sleep"), direction: "forward" });
    expect(boxes(awaited, "frontier").map((node) => [node.reason, node.label])).toEqual([["external-code", "asyncio.sleep"]]);
    expect(boxes(awaited, "terminal")).toEqual([]);
    // So does an `await` of a name bound once to that call; a name bound twice names no callee.
    const forward = (name: string, fn: string) => anchorGraphOp(session, { ...at("app/external.py", name, `def ${fn}(`), direction: "forward" });
    expect(boxes(forward("first", "later"), "frontier").map((node) => [node.reason, node.label])).toEqual([["external-code", "asyncio.create_task"]]);
    expect(boxes(forward("first", "later"), "terminal")).toEqual([]);
    for (const [name, fn] of [["second", "rebound"], ["fourth", "given"], ["fifth", "found"]]) expect(boxes(forward(name, fn), "frontier").filter((node) => node.reason === "external-code"), fn).toEqual([]);
    expect(boxes(forward("third", "later_used"), "frontier")).toEqual([]);
    expect(boxes(forward("third", "later_used"), "terminal").map((node) => node.label)).toEqual(["return slept"]);
    const used = anchorGraphOp(session, { ...at("app/external.py", "job", "wait_for"), direction: "forward" });
    expect(boxes(used, "frontier")).toEqual([]);
    expect(boxes(used, "terminal").map((node) => node.label)).toEqual(["return done"]);
  });

  it("keeps an argument that a library row does not pass out of the result", () => {
    // `asyncio.wait_for(job, limit)` returns what `job` does: the timeout leaves through the call.
    const origins = (text: string, near: string) => {
      const graph = anchorGraphOp(session, { ...at("app/external.py", text, near), direction: "backward" });
      return [...new Set(boxes(graph).filter((node) => node.side === "up" && node.elementKind === "parameter").map((node) => node.label))].sort();
    };
    expect(origins("done", "return done")).toEqual(["job"]);
    expect(origins("asyncio.wait_for(job, limit)", "asyncio.wait_for(job, limit)")).toEqual(["job"]);
    expect(origins("asyncio.wait_for(waiting, timeout=bound)", "asyncio.wait_for(waiting, timeout=bound)")).toEqual(["waiting"]);
    // The row counts by position: an awaitable given by name is not lost.
    expect(origins("asyncio.wait_for(fut=waiting, timeout=bound)", "asyncio.wait_for(fut=waiting, timeout=bound)")).toEqual(["bound", "waiting"]);
    const timeout = anchorGraphOp(session, { ...at("app/external.py", "limit", "def waited"), direction: "forward" });
    expect(boxes(timeout, "frontier").map((node) => [node.reason, node.label])).toEqual([["external-code", "asyncio.wait_for"]]);
    expect(boxes(timeout, "terminal")).toEqual([]);
    // A cursor in a number traces the number, not the call around it.
    const { file, span } = at("app/external.py", "2.5", "timeout=2.5");
    const caret = { ...span, startColumn: span.startColumn + 1, endColumn: span.startColumn + 1 };
    const fixed = anchorGraphOp(session, { file, span: caret, direction: "forward" });
    expect(fixed.anchor).toMatchObject({ text: "2.5", span });
    expect(boxes(fixed, "frontier").map((node) => [node.reason, node.label])).toEqual([["external-code", "asyncio.wait_for"]]);
    expect(boxes(fixed, "terminal")).toEqual([]);
    // A cursor in a string key still traces the read.
    const read = at("app/external.py", '"label"', "return got.get");
    const inKey = { ...read.span, startColumn: read.span.startColumn + 2, endColumn: read.span.startColumn + 2 };
    expect(anchorGraphOp(session, { file: read.file, span: inKey, direction: "backward" }).anchor.text).toBe('got.get("label")');
  });

  it("takes no origin from a key made only of constants, and keeps a name in a key", () => {
    const origins = (text: string) => {
      const graph = anchorGraphOp(session, { ...at("app/keys.py", text, text), direction: "backward" });
      return [...new Set(boxes(graph).filter((node) => node.side === "up" && (node.elementKind === "literal" || node.elementKind === "parameter")).map((node) => node.label))].sort();
    };
    for (const text of ["rows[1]", "rows[-1]", "rows[1:3]", "rows[::-1]"]) expect(origins(text), text).toEqual(["rows"]);
    for (const text of ['table[0, "a"]', 'table[["a", "b"]]']) expect(origins(text), text).toEqual(["table"]);
    expect(origins("rows[i]")).toEqual(["i", "rows"]);
    expect(origins("rows[i:-1]")).toEqual(["1", "i", "rows"]);
    expect(origins('Literal["on", "off"]')).toEqual(['"off"', '"on"']);
    expect(origins('Literal["forward"]')).toEqual(['"forward"']);
  });

  it("begins a value at a call into code outside the program, walking upstream", () => {
    const graph = anchorGraphOp(session, { ...at("app/external.py", "started", "return started"), direction: "backward" });
    expect(graph.outcome).toBe("ok");
    expect(boxes(graph, "frontier")).toEqual([]);
  });

  it("names a callee external only where the checker resolves it outside the program", () => {
    const facts = (session.tier1() as PythonTier1).facts;
    const external = (label: string) => facts.elements.find((element) => element.l === label)?.a?.externalCallee;
    expect(external("json.dumps(…)")).toBe("json.dumps");
    // A package the checker cannot find is still outside the program by its import.
    expect(external("Engine(…)")).toBe("Engine");
    // `thing` has no annotation, so the checker cannot say where `thing.anything` goes: not named.
    expect(external("thing.anything(…)")).toBeUndefined();
    // A first-party call is entered, never external.
    expect(facts.elements.filter((element) => element.l === "ident(…)").map((element) => element.a?.externalCallee)).toEqual([undefined, undefined]);
    const poked = anchorGraphOp(session, { ...at("app/external.py", "value", "def poke"), direction: "forward" });
    expect(boxes(poked, "frontier").map((node) => node.reason)).not.toContain("external-code");
  });

  it("begins a field at a literal it is built with, and counts a typed return as a use", () => {
    const graph = anchor("app/schemas.py", "Note", 43);
    expect(graph.outcome).toBe("ok");
    const uses = boxes(graph).filter((node) => node.side === "down" && node.line === 49).map((node) => node.note);
    expect(uses.sort()).toEqual(["called here", "returned as it"]);
  });

  it("starts a Flask request at `request` and ends its response at the return or `jsonify`", () => {
    const up = anchorGraphOp(session, { ...at("app/web.py", "payload", "payload = request.json"), direction: "backward" });
    expect(up.outcome).toBe("ok");
    expect(up.origins.map((origin) => origin.label)).toEqual(["the request"]);
    const down = anchorGraphOp(session, { ...at("app/web.py", "payload", "payload = request.json"), direction: "forward" });
    expect(boxes(down, "terminal").map((node) => [node.line, node.elementKind])).toEqual([[14, "http-response"]]);
    // The handler's body is walked too: `request.args.get(…)` reads the request (a `passes-through` row), so its response lands, proven.
    const greet = anchor("app/web.py", "greet", 18);
    expect(greet.outcome).toBe("ok");
    expect(greet.terminals.map((terminal) => terminal.label)).toEqual(['return request.args.get("name", "") → GET /greet']);
    // A parameter that happens to be called `request` is not Flask's.
    const local = anchorGraphOp(session, { ...at("app/web.py", "request", "    return request"), direction: "backward" });
    expect(local.origins).toEqual([]);
  });

  it("enters a function a framework decorator registers, and nothing a wrapper decorates", () => {
    const hello = anchor("app/web.py", "hello", 28);
    expect(hello.outcome).toBe("ok");
    expect(hello.origins.map((origin) => [origin.label, origin.roles])).toEqual([["enters from @click.command → name", ["event"]]]);
    // `@functools.cache` wraps `cached` without registering it: nothing enters it from outside.
    const cached = anchor("app/web.py", "cached", 33);
    expect(cached.origins).toEqual([]);
    expect(boxes(cached, "frontier").map((node) => [node.reason, node.label])).toEqual([["untraced", "value"]]);
  });

  it("enters a function handed to code outside the program, and no helper nothing hands on", () => {
    const token = anchor("app/depends.py", "get_token", 12);
    expect(token.origins.map((origin) => origin.label)).toEqual(["enters from Depends(…) → authorization"]);
    // That FastAPI calls it is assumed, as a library callback is: the trace lands `assumed`, with the assumption as its proof.
    expect(token.outcome).toBe("assumed");
    expect(token.edges.filter((edge) => edge.kind === "request-binding").map((edge) => [edge.status, edge.proof[0]?.kind])).toEqual([["partial", "external-call"]]);
    const helper = anchor("app/depends.py", "helper", 35);
    expect(helper.origins).toEqual([]);
    expect(boxes(helper, "frontier").map((node) => node.reason)).toEqual(["untraced"]);
  });

  it("fills a FastAPI dependency parameter with what its function returns or yields", () => {
    const me = anchor("app/depends.py", "me", 31);
    // `Depends(fn)`'s result → parameter is FastAPI's rule (proven); entering `get_token` is assumed.
    expect(me.edges.filter((edge) => edge.kind === "return-value").every((edge) => edge.status === "proven")).toBe(true);
    // Both `session` (through the `SessionDep` alias and `get_session`'s yield) and `user` (through `get_user`'s return) reach `get_token`'s caller, FastAPI.
    expect(me.origins.map((origin) => origin.label)).toEqual(["enters from Depends(…) → authorization"]);
    expect(boxes(me).some((node) => node.label.includes("query"))).toBe(false);
  });

  it("resolves every Python library model row on the fixture", () => {
    const facts = (session.tier1() as PythonTier1).facts;
    // A row resolves by mypy's name for a call or read, or by its import's name (`fastapi.HTTPException` where fastapi is not installed).
    const resolved = new Set(facts.elements.flatMap((element) => [element.a?.libraryModel, element.a?.importModel]).filter((key): key is string => typeof key === "string"));
    const rows = (JSON.parse(fs.readFileSync(path.join(engineRoot, "models/python.json"), "utf8")) as { rows: { module: string; name?: string; member?: string }[] }).rows;
    expect(rows.length).toBeGreaterThan(60);
    expect(rows.map((row) => `${row.module}#${row.name ?? row.member}`).filter((key) => !resolved.has(key))).toEqual([]);
  });

  it("carries a generator's yields to its caller, and a `@contextmanager`'s yield to `with … as`", () => {
    // `numbered` yields to `again`, which re-yields with `yield from`; `show` prints each entry.
    const lines = anchorGraphOp(session, { file: "app/generators.py", name: "lines", line: 14, direction: "forward" });
    expect(lines.outcome).toBe("ok");
    expect(boxes(lines, "terminal").map((node) => `${node.elementKind}@${node.line}`)).toEqual(["stdout@16"]);
    const label = anchorGraphOp(session, { file: "app/generators.py", name: "label", line: 24, direction: "forward" });
    expect(boxes(label, "terminal").map((node) => `${node.elementKind}@${node.line}`)).toEqual(["stdout@26"]);
    // `reply = yield seed` binds what the caller sends, not `seed`: the yield leaves, and nothing reaches the print.
    const seed = anchorGraphOp(session, { file: "app/generators.py", name: "seed", line: 29, direction: "forward" });
    expect(boxes(seed).some((node) => node.line === 31)).toBe(false);
    expect(boxes(seed, "terminal").map((node) => `${node.elementKind}@${node.line}`)).toEqual(["return@30"]);
  });

  it("ends an argument at the request or command that sends it, and begins the answer there", () => {
    for (const [name, line, answer] of [["note", 6, 8], ["flag", 11, 13]] as const) {
      const sent = anchorGraphOp(session, { file: "app/sends.py", name, line, direction: "forward" });
      expect(sent.outcome, name).toBe("ok");
      expect(boxes(sent, "terminal").map((node) => `${node.elementKind}@${node.line}`), name).toEqual([`external-effect@${line + 1}`]);
      // The answer is the other side's: the argument does not reach the return.
      expect(boxes(sent).some((node) => node.line === answer), name).toBe(false);
    }
    const answer = anchorGraphOp(session, { ...at("app/sends.py", "response", "return response.text"), direction: "backward" });
    expect(boxes(answer, "origin").map((node) => node.elementKind)).toEqual(["fetch-input"]);
    expect(boxes(answer).some((node) => node.label === "note")).toBe(false);
  });

  it("finds a library method by the class a name was built or annotated with, and a manager a model inherits", () => {
    const ends = (name: string, line: number) => boxes(anchorGraphOp(session, { file: "app/stores.py", name, line, direction: "forward" }), "terminal").map((node) => `${node.elementKind}@${node.line}`);
    // `Note.objects.create` is Django's `Model.objects.create`: a database write that also sets the field.
    expect(ends("text", 13)).toEqual(["external-effect@14"]);
    // A query sends its filter value; what it returns is the database's answer.
    expect(ends("term", 17)).toEqual(["external-effect@18"]);
    const found = anchorGraphOp(session, { ...at("app/stores.py", "found", "    return found"), direction: "backward" });
    expect(boxes(found, "origin").map((node) => node.elementKind)).toEqual(["external-read"]);
    // `with Session(engine) as session`: `session.add` is SQLAlchemy's.
    expect(ends("row", 22)).toEqual(["external-effect@24"]);
    // An annotation names the class too: `frame: pd.DataFrame`.
    expect(ends("frame", 38)).toEqual(["file-write@39"]);
    // Rebound to something else, `session` is no longer a Session: its `add` is no database write.
    expect(ends("row", 32)).not.toContain("external-effect@35");
  });

  it("lets a read in a binding's own value see the earlier binding", () => {
    // `text = text.strip()` reads the `text` bound on the line before, not itself.
    const tidy = anchorGraphOp(session, { ...at("app/rebind.py", "text", "    return text"), direction: "backward" });
    expect([...new Set(boxes(tidy).filter((node) => node.elementKind === "parameter").map((node) => `${node.label}@${node.line}`))]).toEqual(["raw@1"]);
    // A later binding is not seen by an earlier read: `other` holds `raw.lower()`, never the literal.
    const other = anchorGraphOp(session, { ...at("app/rebind.py", "other", "    return other"), direction: "backward" });
    expect(boxes(other).some((node) => node.line === 10)).toBe(false);
  });

  it("names a file that did not parse, and a name that is not on its line", () => {
    expect(() => anchor("app/broken.py", "broken", 1)).toThrow(/No broken on line 1 of broken\.py: the file did not parse \(syntax error on line 1/);
    expect(() => anchor("app/models.py", "Order", 5)).toThrow(/^No Order on line 5 of models\.py$/);
  });

  describe("scope bindings, callable values and destructuring (app/scopes.py)", () => {
    const def = (name: string) => definitions("app/scopes.py").find((item) => item.name === name)!.line;
    const forward = (fn: string, param: string) => anchorGraphOp(session, { file: "app/scopes.py", name: param, line: def(fn), direction: "forward" });
    const ends = (graph: AnchorGraphResult) => boxes(graph).filter((node) => node.kind === "terminal" || node.kind === "boundary" || node.kind === "frontier").map((node) => `${node.kind} ${node.elementKind}@${node.line}`);

    it("binds a `global` write in the module, where another function reads it, whichever is defined first", () => {
      const graph = forward("set_label", "name");
      expect(graph.outcome).toBe("ok");
      expect(ends(graph)).toEqual([`terminal stdout@${def("show_label") + 1}`]);
    });

    it("joins a write to a module name's key to reads of that key only", () => {
      const graph = forward("remember", "theme");
      expect(graph.outcome).toBe("ok");
      expect(ends(graph)).toEqual([`terminal stdout@${def("show_state") + 1}`]);
    });

    it("binds a `nonlocal` write in the enclosing function", () => {
      expect(ends(forward("make_counter", "start"))).toEqual([`terminal return@${def("make_counter") + 6}`]);
    });

    it("leaves through a closure an entry returns, and stops at one a called function returns", () => {
      const entry = forward("make_prefixer", "prefix");
      expect(entry.outcome).toBe("ok");
      expect(ends(entry)).toEqual([`terminal return@${def("make_prefixer") + 2}`]);
      // `make_wrapper` is called by `use_prefixer`: its closure goes to that caller, which calls it, so where its result goes is not proven here.
      expect(ends(forward("make_wrapper", "word"))).toEqual([`boundary return@${def("make_wrapper") + 2}`]);
    });

    it("enters a local def, a `functools.partial` and a spread `**options` as calls", () => {
      expect(forward("shout", "text").outcome).toBe("ok");
      const partial = forward("broadcast", "message");
      expect(partial.outcome).toBe("ok");
      expect(ends(partial)).toEqual([`terminal stdout@${def("send") + 1}`]);
      const spread = forward("describe_all", "options");
      expect(spread.outcome).toBe("ok");
      // `title` has no default, so it must come from `**options`; `size` may.
      const bindings = spread.edges.filter((edge) => edge.kind === "argument-binding").map((edge) => edge.status).sort();
      expect(bindings).toEqual(["partial", "proven"]);
    });

    it("calls the function every call site passes for a parameter, and nothing when they differ", () => {
      const same = forward("print_each", "items");
      expect(same.outcome).toBe("ok");
      expect(ends(same)).toEqual([`terminal stdout@${def("apply_each") + 2}`]);
      // `run_twice` gets `print` once and `len` once: its `fn(item)` stays code the walk cannot see.
      expect(ends(forward("run_both", "items"))).toEqual([`frontier call-result@${def("run_twice") + 2}`]);
    });

    it("binds a `match` capture from the subject", () => {
      expect(ends(forward("handle", "command"))).toEqual([`terminal stdout@${def("handle") + 3}`]);
    });

    it("finds a write's row by the receiver's class: a file handle's, never a StringIO's", () => {
      expect(ends(forward("save", "note"))).toEqual([`terminal file-write@${def("save") + 2}`]);
      expect(ends(forward("buffer", "note"))).toEqual([`frontier call-result@${def("buffer") + 2}`]);
    });

    it("binds the arguments a library call hands to the function it is given", () => {
      for (const fn of ["threaded", "queue_audit"]) {
        const graph = forward(fn, "note");
        expect(graph.outcome, fn).toBe("ok");
        expect(ends(graph), fn).toEqual([`terminal stdout@${def("audit") + 1}`]);
      }
      // `pool.submit(upper, note)` returns a future that holds `upper`'s return; `future.result()` gives it back.
      const pooled = forward("pooled", "note");
      expect(pooled.outcome).toBe("ok");
      expect(ends(pooled)).toEqual([`terminal stdout@${def("pooled") + 3}`]);
    });

    it("fills a route dependency's marked parameter from the request, through a dependency chain", () => {
      const who = anchor("app/scopes.py", "who", def("who"));
      expect(who.outcome).toBe("ok");
      expect(who.origins.map((origin) => origin.label)).toEqual(["Depends(bearer) header authorization"]);
    });
  });
});
