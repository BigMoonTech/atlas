-- Where, with a place name when the reference list can supply one.

CREATE OR REPLACE VIEW mart.location AS
SELECT l.location_id, l.kind, l.started_at, l.ended_at, l.latitude, l.longitude, l.accuracy_m, l.label,
       p.city, p.region, p.country, l.seen_on, l.sources
FROM core.location l
LEFT JOIN core.place_cell p
       ON p.lat2 = round(l.latitude, 2) AND p.lon2 = round(l.longitude, 2);

-- One row per day and place: "on this day I was in ...". Without place names
-- the grouping falls back to ~10 km squares.
CREATE OR REPLACE VIEW mart.day_place AS
SELECT CAST(started_at AS DATE)                                AS day,
       city, region, country,
       min(started_at)                                         AS first_at,
       -- a move ends somewhere else, so only a visit's end counts for this place
       max(CASE WHEN kind = 'visit' THEN coalesce(ended_at, started_at) ELSE started_at END) AS last_at,
       count(*)                                        AS n_points,
       round(avg(latitude), 4)                         AS latitude,
       round(avg(longitude), 4)                        AS longitude,
       list_sort(list_distinct(list(kind)))            AS kinds
FROM mart.location
GROUP BY CAST(started_at AS DATE), city, region, country,
         CASE WHEN city IS NULL THEN round(latitude, 1) END,
         CASE WHEN city IS NULL THEN round(longitude, 1) END;
