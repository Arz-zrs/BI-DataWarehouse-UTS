from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.load_dims import DimensionLoader

logger = EtlLogger(DW_DB)
loader = DimensionLoader(DW_DB, logger)

print(f"run_id = {logger.run_id}")
with logger.job("load_dims", "dims") as stats:
    result = loader.load_all()
    stats["loaded"] = sum(result.values())
    stats["rejected"] = loader.rejected

print(f"\nloaded {stats['loaded']:,} rows; rejected {stats['rejected']:,}")
if stats["rejected"]:
    print("Inspect: SELECT reason, count(*) FROM etl.etl_reject GROUP BY 1;")