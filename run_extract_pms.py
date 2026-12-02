from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.staging import StagingWriter
from etl.extractors.pms import PmsExtractor

logger = EtlLogger(DW_DB)
writer = StagingWriter(DW_DB)
extractor = PmsExtractor(writer, logger)

print(f"run_id = {logger.run_id}")
with logger.job("extract_pms", "pms") as stats:
    stats["extracted"] = extractor.extract()

promoted = logger.promote_watermarks()   # only after the job succeeded
print(f"extracted {stats['extracted']:,} rows; watermarks promoted: {promoted}")