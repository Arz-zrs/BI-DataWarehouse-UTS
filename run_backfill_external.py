from datetime import date
from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.staging import StagingWriter
from etl.extractors.api import WeatherApiExtractor, FxApiExtractor

FROM = date(2014, 1, 1)
logger = EtlLogger(DW_DB)
writer = StagingWriter(DW_DB)

print(f"run_id = {logger.run_id} (external backfill from {FROM})")
failed = []
for job_name, extractor in [
    ("backfill_weather", WeatherApiExtractor(writer, logger, backfill_from=FROM, force=True)),
    ("backfill_fx",      FxApiExtractor(writer, logger, backfill_from=FROM, force=True)),
]:
    print(f"[{job_name}]")
    try:
        with logger.job(job_name, extractor.name) as stats:
            stats["extracted"] = extractor.extract()
        print(f"  -> {stats['extracted']:,} rows")
    except Exception as exc:
        failed.append(job_name)
        print(f"  -> FAILED: {exc}")

if failed:
    print("Backfill incomplete; watermarks NOT promoted.")
    raise SystemExit(1)
print(f"Watermarks promoted: {logger.promote_watermarks()}")