import json, sys  # "scripts import no json or sys": two findings, one per package

print(json.dumps(sys.argv))
