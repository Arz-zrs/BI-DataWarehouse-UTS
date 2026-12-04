from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.load_facts import FactLoader

logger = EtlLogger(DW_DB)
loader = FactLoader(DW_DB, logger)

print(f"run_id = {logger.run_id}")
with logger.job("load_facts", "dw") as stats:
    result = loader.run_all()
    stats["loaded"] = sum(result.values())
    stats["rejected"] = loader.rejected

print(f"\nloaded {stats['loaded']:,} rows; rejected {stats['rejected']:,}")