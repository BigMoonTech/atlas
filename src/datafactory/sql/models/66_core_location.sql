-- Everywhere a device is known to have been: Timeline visits, moves and path
-- points, workout routes, and the GPS stamped into photos. One row per
-- distinct (kind, instant, spot), however many exports recorded it.

CREATE OR REPLACE TABLE core.location AS
WITH obs AS (
    SELECT device_id, source_type, kind, started_at, ended_at, latitude, longitude, accuracy_m, label
    FROM stg.location_obs
    WHERE latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
    UNION ALL
    SELECT device_id, 'photo', 'photo', taken_at, NULL, latitude, longitude, NULL, NULL
    FROM core.photo
    WHERE latitude IS NOT NULL AND longitude IS NOT NULL AND taken_at IS NOT NULL
)
SELECT
    md5(concat_ws('|', kind, CAST(epoch_ms(started_at) AS VARCHAR), round(latitude, 5), round(longitude, 5))) AS location_id,
    kind,
    started_at,
    max(ended_at)                                 AS ended_at,
    round(latitude, 5)                          AS latitude,
    round(longitude, 5)                         AS longitude,
    min(accuracy_m)                             AS accuracy_m,
    max(label)                                  AS label,
    list_sort(list_distinct(list(device_id)))   AS seen_on,
    list_sort(list_distinct(list(source_type))) AS sources
FROM obs
GROUP BY kind, started_at, round(latitude, 5), round(longitude, 5);

-- Name each ~1 km cell after the nearest town in the reference list, when one
-- is within about 55 km. Empty unless `factory places install` has been run.
CREATE OR REPLACE TABLE core.place_cell AS
WITH cells AS (
    SELECT DISTINCT round(latitude, 2) AS lat2, round(longitude, 2) AS lon2 FROM core.location
),
ranked AS (
    SELECT c.lat2, c.lon2, r.name, r.region, r.country,
           111.2 * sqrt(pow(r.latitude - c.lat2, 2)
                        + pow((r.longitude - c.lon2) * cos(radians(c.lat2)), 2)) AS km
    FROM cells c
    JOIN ref.city r
      ON r.latitude BETWEEN c.lat2 - 0.5 AND c.lat2 + 0.5
     AND r.longitude BETWEEN c.lon2 - 0.7 AND c.lon2 + 0.7
)
SELECT lat2, lon2, arg_min(name, km) AS city, arg_min(region, km) AS region,
       arg_min(country, km) AS country, round(min(km), 1) AS km
FROM ranked
GROUP BY lat2, lon2;
