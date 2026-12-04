from .db import connect

REQUIRED = [
    "dw.dim_date", "dw.dim_property", "dw.dim_room_type", "dw.dim_channel",
    "dw.dim_guest", "dw.dim_weather",
    "dw.fact_reservation", "dw.fact_daily_room_occupancy", "dw.fact_revenue",
    "dw.fact_kpi_target", "dw.ref_rate_card",
    "etl.etl_log", "etl.etl_watermark", "etl.etl_reject", "etl.etl_file",
    "etl.map_room_type", "etl.map_room_type_name", "etl.fx_rate",
    "staging.pms_reservation", "staging.c_reservation", "staging.c_res_key",
]


def require_tables(dw_cfg):
    with connect(dw_cfg) as conn, conn.cursor() as cur:
        missing = []
        for name in REQUIRED:
            cur.execute("SELECT to_regclass(%s)", (name,))
            if cur.fetchone()[0] is None:
                missing.append(name)
    if missing:
        raise SystemExit(f"Schema incomplete, refusing to run. Missing: {missing}")