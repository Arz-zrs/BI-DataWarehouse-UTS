\set ON_ERROR_STOP on

CREATE OR REPLACE FUNCTION etl.try_numeric(p_text text)
RETURNS numeric
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$
    SELECT CASE
             WHEN btrim(p_text) ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)$'
             THEN btrim(p_text)::numeric
             ELSE NULL
           END
$$;

-- Date validity needs a real cast (2026-02-30 matches the regex but is not a date)
CREATE OR REPLACE FUNCTION etl.try_date(p_text text)
RETURNS date
LANGUAGE plpgsql STABLE PARALLEL SAFE AS
$$
BEGIN
    IF btrim(p_text) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
        RETURN btrim(p_text)::date;
    END IF;
    RETURN NULL;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;