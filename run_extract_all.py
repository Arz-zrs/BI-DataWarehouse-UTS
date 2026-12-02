from etl.config import DW_DB
from etl.logger import EtlLogger
from etl.staging import StagingWriter
from etl.extractors.pms import PmsExtractor
from etl.extractors.files import CsvExtractor, ExcelExtractor
from etl.extractors.api import WeatherApiExtractor, FxApiExtractor

logger = EtlLogger(DW_DB)
writer = StagingWriter(DW_DB)

JOBS = [
    ("extract_pms",     PmsExtractor(writer, logger)),
    ("extract_csv",     CsvExtractor(writer, logger)),
    ("extract_xlsx",    ExcelExtractor(writer, logger)),
    ("extract_weather", WeatherApiExtractor(writer, logger)),
    ("extract_fx",      FxApiExtractor(writer, logger)),
]

print(f"run_id = {logger.run_id}")
failed = []
for job_name, extractor in JOBS:
    print(f"[{job_name}]")
    try:
        with logger.job(job_name, extractor.name) as stats:
            stats["extracted"] = extractor.extract()
        print(f"  -> {stats['extracted']:,} rows")
    except Exception as exc:
        failed.append((job_name, str(exc)))
        print(f"  -> FAILED: {exc}")

if failed:
    print(f"\n{len(failed)} job(s) failed; watermarks NOT promoted.")
    raise SystemExit(1)

print(f"\nAll jobs OK. Watermarks promoted: {logger.promote_watermarks()}")