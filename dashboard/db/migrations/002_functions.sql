-- Tolerant parsers for sheet text. They never raise: bad input -> NULL.

CREATE OR REPLACE FUNCTION core.to_date(t text) RETURNS date
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    s text := upper(btrim(coalesce(t, '')));
    m text[];
    y int;
BEGIN
    IF s = '' THEN RETURN NULL; END IF;
    s := regexp_replace(s, '\s+\d{1,2}:\d{2}(:\d{2})?.*$', '');           -- drop a time part
    -- 16-May-23 / 1-June-23 / 23-July-2023 / 16 MAY 2023
    m := regexp_match(s, '^(\d{1,2})[-/ .]+([A-Z]{3})[A-Z]*[-/ .,]+(\d{2,4})$');
    IF m IS NOT NULL THEN
        y := m[3]::int; IF y < 100 THEN y := y + 2000; END IF;
        RETURN to_date(m[1] || '-' || initcap(m[2]) || '-' || y, 'DD-Mon-YYYY');
    END IF;
    -- 2025-04-17
    m := regexp_match(s, '^(\d{4})-(\d{1,2})-(\d{1,2})');
    IF m IS NOT NULL THEN RETURN make_date(m[1]::int, m[2]::int, m[3]::int); END IF;
    -- 17-04-2025 (day first, India)
    m := regexp_match(s, '^(\d{1,2})[-.](\d{1,2})[-.](\d{2,4})$');
    IF m IS NOT NULL THEN
        y := m[3]::int; IF y < 100 THEN y := y + 2000; END IF;
        RETURN make_date(y, m[2]::int, m[1]::int);
    END IF;
    -- 1/29/2025 (Google display, month first); fall back to day first when month > 12
    m := regexp_match(s, '^(\d{1,2})/(\d{1,2})/(\d{2,4})$');
    IF m IS NOT NULL THEN
        y := m[3]::int; IF y < 100 THEN y := y + 2000; END IF;
        IF m[1]::int > 12 THEN RETURN make_date(y, m[2]::int, m[1]::int); END IF;
        RETURN make_date(y, m[1]::int, m[2]::int);
    END IF;
    RETURN NULL;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION core.to_num(t text) RETURNS numeric
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE s text := regexp_replace(coalesce(t, ''), '[^0-9.\-]', '', 'g');
BEGIN
    IF s = '' OR s = '-' OR s = '.' THEN RETURN NULL; END IF;
    RETURN s::numeric;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION core.to_bool(t text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE upper(btrim(coalesce(t, '')))
        WHEN 'TRUE' THEN true WHEN 'YES' THEN true WHEN 'Y' THEN true WHEN '1' THEN true
        WHEN 'FALSE' THEN false WHEN 'NO' THEN false WHEN 'N' THEN false WHEN '0' THEN false
        ELSE NULL END
$$;

-- 'EXTRUDER No-60' == 'EXTRUDER NO - 60' == 'EXTRUDER NO.60'  (same rule as the Python worker)
CREATE OR REPLACE FUNCTION core.norm_name(t text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT nullif(regexp_replace(
               regexp_replace(upper(replace(coalesce(t, ''), chr(160), ' ')), '\mNO\M\.?|NUMBER', '', 'g'),
               '[^A-Z0-9]', '', 'g'), '')
$$;

CREATE OR REPLACE FUNCTION core.blank(t text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT nullif(btrim(t), '') $$;
