from app.services.markers import collect_markers_for_text
from app.services.python.python_analysis import PythonTreeSitterAnalyzer

PYTHON_CODE = """
import os
from typing import List

class MyClass:
    def __init__(self):
        self.value = 0
    
    def increment(self, amount: int) -> int:
        if amount > 0:
            self.value += amount
        return self.value

def independent_function(x):
    try:
        if x > 10:
            return x * 2
    except Exception:
        pass
    return x

# Control block scopes
if __name__ == "__main__":
    obj = MyClass()
    for i in range(5):
        obj.increment(i)

lambda_func = lambda x: x + 1
"""

def test_python_analysis_basics(tmp_path):
    f = tmp_path / "test.py"
    f.write_text(PYTHON_CODE, encoding="utf-8")
    
    analyzer = PythonTreeSitterAnalyzer()
    metrics = analyzer.analyze_file(str(f))
    
    assert metrics.nloc > 0
    assert metrics.python_import_count == 2 # import os, from typing ...
    
    # Check classes
    assert metrics.classes_count == 1
    
    # Check scopes
    # Expected top-level scopes:
    # - (imports) (synthetic)
    # - MyClass (class)
    # - independent_function (function)
    # - lambda (lambda)
    # Note: "if __name__ == '__main__':" is at top level but is a control block, 
    # so it should NOT appear in function_list.
    
    top_level_names = [f.name for f in metrics.function_list]
    assert "(imports)" in top_level_names
    assert "(class) MyClass" in top_level_names
    assert "independent_function" in top_level_names
    assert "(lambda)" in top_level_names
    assert "(if)" not in top_level_names
    
    # Check MyClass children
    my_class = next(f for f in metrics.function_list if f.name == "(class) MyClass")
    class_children_names = [c.name for c in my_class.children]
    assert "increment" in class_children_names
    assert "__init__" in class_children_names
    
    # Check increment complexity
    increment = next(c for c in my_class.children if c.name == "increment")
    # Complexity: 1 (base) + 1 (if) = 2.
    assert increment.cyclomatic_complexity == 2
    
    # Check independent_function
    # def independent_function(x):
    #     try:
    #         if x > 10:
    #             return x * 2
    #     except Exception:
    #         pass
    #     return x
    # Complexity:
    # 1 (base)
    # + 0 (try - not a branch usually, but maybe we count it? 
    #      Our implementation does NOT count 'try' as complexity in complexity_node_types 
    #      (removed from list or kept? I kept it removed based on typical CC rules, but let's check code).
    #      Wait, in my edit I removed 'try_statement' from complexity_node_types but kept 'except_clause'.
    # + 1 (if)
    # + 1 (except)
    # Total = 3
    indep = next(f for f in metrics.function_list if f.name == "independent_function")
    assert indep.cyclomatic_complexity == 3
    
    # Verify no Scope children for try/if inside independent_function
    assert len(indep.children) == 0


def test_python_control_blocks(tmp_path):
    code = """
def foo():
    for i in range(10):
        if i % 2 == 0:
            print(i)
    """
    f = tmp_path / "control.py"
    f.write_text(code, encoding="utf-8")
    
    analyzer = PythonTreeSitterAnalyzer()
    metrics = analyzer.analyze_file(str(f))
    
    function_scopes = [fn for fn in metrics.function_list if fn.name != "(imports)"]
    foo = function_scopes[0]
    assert foo.name == "foo"
    
    # foo should have NO children (scopes), because 'for' and 'if' are not scopes anymore
    assert len(foo.children) == 0
    
    # Complexity of foo:
    # 1 (base) + 1 (for) + 1 (if) = 3
    assert foo.cyclomatic_complexity == 3


def test_python_elif_and_conditional_expression_are_decision_points(tmp_path):
    # Like TypeScript's `else if` (an if_statement) and `?:`: each adds 1.
    code = """
def pick(a, b):
    if a == 1:
        r = 1
    elif a == 2:
        r = 2
    elif a == 3:
        r = 3
    else:
        r = 4
    return b if r else 0
"""
    f = tmp_path / "elif.py"
    f.write_text(code, encoding="utf-8")

    metrics = PythonTreeSitterAnalyzer().analyze_file(str(f))
    pick = [fn for fn in metrics.function_list if fn.name == "pick"][0]
    # 1 (base) + if + 2 elif + conditional expression
    assert pick.cyclomatic_complexity == 5

    notes = [m["note"] for m in collect_markers_for_text(code, ".py")["complexity"]]
    assert notes == ["if", "elif", "elif", "if-else expression"]


def test_python_import_scope_loc_and_largest_block(tmp_path):
    code = """import os
import sys
import math

def run():
    return 1
"""
    f = tmp_path / "imports.py"
    f.write_text(code, encoding="utf-8")

    analyzer = PythonTreeSitterAnalyzer()
    metrics = analyzer.analyze_file(str(f))

    imp = next((fn for fn in metrics.function_list if fn.name == "(imports)"), None)
    assert imp is not None
    # Total import LOC: 3 single-line import statements across file.
    assert imp.nloc == 3
    # Largest contiguous block is the 3-line import header at lines 1-3.
    assert imp.start_line == 1
    assert imp.end_line == 3
    


def test_node_positions_are_ints_for_every_node():
    """
    Regression for issue #11: tree-sitter 0.26.0 corrupted memory when reading
    Node.start_point/end_point, crashing analysis (malloc errors) or yielding
    bytes where ints were expected. Walk every node to catch binding regressions.
    """
    from pathlib import Path

    analyzer = PythonTreeSitterAnalyzer()
    source = Path(__file__).resolve().parents[1].joinpath("app", "run.py").read_bytes()
    tree = analyzer.parser.parse(source)

    stack = [tree.root_node]
    visited = 0
    while stack:
        node = stack.pop()
        visited += 1
        assert isinstance(node.start_point.row, int)
        assert isinstance(node.end_point.row, int)
        assert node.start_point.row <= node.end_point.row
        stack.extend(node.children)

    assert visited > 100


def test_python_lambda_is_one_function(tmp_path):
    # #608: the `lambda` keyword token has the node type `lambda` too, so each lambda was two scopes.
    code = "def a():\n    return 1\n\n\ndef b():\n    return 2\n\n\nc = lambda x: x\nd = lambda: 0\n"
    f = tmp_path / "lambdas.py"
    f.write_text(code, encoding="utf-8")
    metrics = PythonTreeSitterAnalyzer().analyze_file(str(f))

    def walk(fns):
        for fn in fns:
            yield fn
            yield from walk(fn.children)

    scopes = [fn for fn in walk(metrics.function_list) if fn.name != "(imports)"]
    assert sorted(fn.name for fn in scopes) == ["(lambda)", "(lambda)", "a", "b"]
    assert sum(fn.cyclomatic_complexity for fn in scopes) == 4
