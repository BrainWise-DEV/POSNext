"""Compare the browser's seeded identity inputs with the server implementation."""

import importlib.util
import json
import sys

spec = importlib.util.spec_from_file_location("offline_identity", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
data = json.load(sys.stdin)
identities = []
for sale in data["sales"]:
	text = json.dumps([1, module.sale_facts(sale), data["nonce"]], ensure_ascii=False, separators=(",", ":"))
	identities.append({"offline_id": f'{data["nonce"]}-{module.identity_hash(text)}', "identity_text": text})
json.dump({"numbers": [module._number(value) for value in data["numbers"]], "identities": identities}, sys.stdout)
