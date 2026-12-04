from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.transform import Transformer

logger = EtlLogger(DW_DB)
tf = Transformer(DW_DB, logger)

print(f"run_id = {logger.run_id}")
with logger.job("transform", "staging") as stats:
    result = tf.run_all()
    stats["loaded"] = sum(result.values())
    stats["rejected"] = tf.rejected

print(f"\ntransformed {stats['loaded']:,} rows; rejected {stats['rejected']:,}")
for why, n in sorted(tf.reject_reasons.items(), key=lambda x: -x[1]):
    print(f"  {n:>4}  {why}")