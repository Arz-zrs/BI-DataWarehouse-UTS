\set ON_ERROR_STOP on

\c dw_db
GRANT USAGE, CREATE ON SCHEMA staging, dw, etl, mart TO etl_writer;
GRANT ALL ON ALL TABLES    IN SCHEMA staging, dw, etl, mart TO etl_writer;
GRANT ALL ON ALL SEQUENCES IN SCHEMA staging, dw, etl, mart TO etl_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA staging, dw, etl, mart GRANT ALL ON TABLES TO etl_writer;
ALTER DEFAULT PRIVILEGES IN SCHEMA staging, dw, etl, mart GRANT ALL ON SEQUENCES TO etl_writer;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_writer IN SCHEMA staging, dw, etl, mart
    GRANT ALL ON TABLES TO etl_writer;

-- BI role: mart only, read only
GRANT USAGE ON SCHEMA mart TO bi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO bi_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA mart GRANT SELECT ON TABLES TO bi_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE etl_writer IN SCHEMA mart GRANT SELECT ON TABLES TO bi_reader;
REVOKE ALL ON SCHEMA staging, dw, etl FROM bi_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA staging, dw, etl FROM bi_reader;

\c pms_db
DO $$
DECLARE s text;
BEGIN
    FOREACH s IN ARRAY ARRAY['pms_p1','pms_p2','pms_p3','pms_p4','pms_p5'] LOOP
        EXECUTE format('GRANT USAGE, CREATE ON SCHEMA %I TO pms_app', s);
        EXECUTE format('GRANT ALL ON ALL TABLES IN SCHEMA %I TO pms_app', s);
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO etl_writer', s);
        EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO etl_writer', s);
        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE pms_app IN SCHEMA %I
                        GRANT SELECT ON TABLES TO etl_writer', s);
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I
                        GRANT SELECT ON TABLES TO etl_writer', s);
    END LOOP;
END $$;