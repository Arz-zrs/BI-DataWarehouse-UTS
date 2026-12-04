import sys
from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.dq import DataQuality

scope = "full" if "--full" in sys.argv else "batch"
logger = EtlLogger(DW_DB)
print(f"run_id = {logger.run_id}  scope = {scope}")

results, failures = DataQuality(DW_DB, logger).run(scope=scope)
if failures:
    print("\nFAILED: " + "; ".join(f"{n} ({m})" for n, m in failures))
    raise SystemExit(1)
print("\nAll blocking checks passed.")