import shutil
from pathlib import Path
import pandas as pd
from ..config import OTA_INBOX_DIR, OTA_ARCHIVE_DIR, STATIC_DIR
from ..util import sha256_file
from .base import BaseExtractor

TVL_COLS = ["booking_ref", "hotel_code", "checkin", "checkout",
            "room_category", "gross_amount", "commission_pct", "status"]
AGD_COLS = ["ref_no", "property", "arrival_date", "departure_date",
            "room_name", "net_rate", "currency", "commission", "booking_status"]

OTA_VENDORS = {
    "traveloka": ("staging.ota_traveloka", TVL_COLS),
    "agoda":     ("staging.ota_agoda", AGD_COLS),
}

# Static CSVs stay in place; reloaded only when their SHA-256 changes
STATIC_CSV = {
    "libur_nasional.csv": ("staging.holiday",
                           ["date", "holiday_name", "is_cuti_bersama"], "holiday"),
    "room_type_mapping.csv": ("staging.room_type_mapping",
                              ["source_name_norm", "room_type_code"], "room_type_map"),
}


def _clean(value):
    """Empty -> NULL. No trimming or parsing here: that belongs to Transform."""
    return None if pd.isna(value) or value == "" else value


class CsvExtractor(BaseExtractor):
    name = "csv"

    def __init__(self, writer, logger, inbox=None, archive=None, static_dir=None):
        super().__init__(writer, logger)
        self.inbox = Path(inbox or OTA_INBOX_DIR)
        self.archive = Path(archive or OTA_ARCHIVE_DIR)
        self.static = Path(static_dir or STATIC_DIR)
        self.archive.mkdir(parents=True, exist_ok=True)

    def extract(self) -> int:
        return self._ota() + self._static()

    def _detect(self, path):
        try:
            header = set(pd.read_csv(path, nrows=0, dtype=str).columns)
        except Exception as exc:
            self.logger.reject(self.name, path.name, path.name,
                               f"unreadable CSV: {exc}")
            return None
        for vendor, (table, cols) in OTA_VENDORS.items():
            if set(cols).issubset(header):
                return vendor, table, cols
        self.logger.reject(self.name, path.name, path.name,
                           "header matches no known OTA format",
                           {"columns": sorted(header)})
        return None

    def _move(self, path, digest, subfolder=None):
        target_dir = self.archive / subfolder if subfolder else self.archive
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / path.name
        if dest.exists():
            dest = target_dir / f"{path.stem}_{digest[:8]}{path.suffix}"
        shutil.move(str(path), str(dest))
        return str(dest)

    def _ota(self) -> int:
        total = 0
        for path in sorted(self.inbox.glob("*.csv")):
            digest = sha256_file(path)

            if self.logger.file_state(path.name) is not None:
                dest = self._move(path, digest)
                print(f"  {path.name}: already processed, archived to {dest}")
                continue

            detected = self._detect(path)
            if detected is None:
                dest = self._move(path, digest, "_unknown")
                self.logger.mark_file(path.name, digest, "unknown", 0, dest)
                continue

            vendor, table, cols = detected
            df = pd.read_csv(path, dtype=str, keep_default_na=False)
            rows = ((*(_clean(rec.get(c)) for c in cols), path.name, self.run_id)
                    for rec in df.to_dict("records"))
            n = self.writer.copy(table, [*cols, "_source_file", "_batch_id"], rows)

            dest = self._move(path, digest)
            self.logger.mark_file(path.name, digest, vendor, n, dest)
            total += n
            print(f"  {path.name}: {n:,} rows -> {table}")
        return total

    def _static(self) -> int:
        total = 0
        for fname, (table, cols, vendor) in STATIC_CSV.items():
            path = self.static / fname
            if not path.exists():
                print(f"  {fname}: not found, skipped")
                continue

            digest = sha256_file(path)
            if self.logger.file_state(fname) == digest:
                print(f"  {fname}: unchanged, skipped")
                continue

            df = pd.read_csv(path, dtype=str, keep_default_na=False)
            missing = set(cols) - set(df.columns)
            if missing:
                raise ValueError(f"{fname}: missing columns {sorted(missing)}")

            self.writer.truncate([table])
            rows = ((*(_clean(rec.get(c)) for c in cols), path.name, self.run_id)
                    for rec in df.to_dict("records"))
            n = self.writer.copy(table, [*cols, "_source_file", "_batch_id"], rows)
            self.logger.mark_file(fname, digest, vendor, n, str(path))
            total += n
            print(f"  {fname}: {n:,} rows -> {table} (full replace)")
        return total


SHEETS = {
    "tarif":  ("staging.rate_card",
               ["property_id", "room_type", "season", "rate_idr"],
               ["property_code", "room_type_code", "season", "rate_idr"]),
    "target": ("staging.kpi_target",
               ["property_id", "month", "target_occupancy", "target_revenue"],
               ["property_code", "month", "target_occupancy", "target_revenue_idr"]),
}


class ExcelExtractor(BaseExtractor):
    name = "excel"

    def __init__(self, writer, logger, static_dir=None,
                 filename="tarif_target_2026.xlsx"):
        super().__init__(writer, logger)
        self.static = Path(static_dir or STATIC_DIR)
        self.filename = filename

    def extract(self) -> int:
        path = self.static / self.filename
        if not path.exists():
            print(f"  {self.filename}: not found, skipped")
            return 0

        digest = sha256_file(path)
        if self.logger.file_state(self.filename) == digest:
            print(f"  {self.filename}: unchanged, skipped")
            return 0

        total = 0
        for sheet, (table, src_cols, stg_cols) in SHEETS.items():
            df = pd.read_excel(path, sheet_name=sheet, dtype=str, engine="openpyxl")
            missing = set(src_cols) - set(df.columns)
            if missing:
                raise ValueError(f"{self.filename}[{sheet}]: missing {sorted(missing)}")

            self.writer.truncate([table])
            rows = ((*(_clean(rec.get(c)) for c in src_cols), path.name, self.run_id)
                    for rec in df.to_dict("records"))
            n = self.writer.copy(table, [*stg_cols, "_source_file", "_batch_id"], rows)
            total += n
            print(f"  {self.filename}[{sheet}]: {n:,} rows -> {table}")

        self.logger.mark_file(self.filename, digest, "xlsx", total, str(path))
        return total