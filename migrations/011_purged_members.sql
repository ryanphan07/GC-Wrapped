-- Members whose data was purged at their request (`gcw purge-member`). The load step leaves their
-- messages and reactions out, so re-ingesting an older export cannot bring them back. The key is the
-- warehouse's member_key (dbt/macros/member_key.sql); no name is stored here.
CREATE TABLE raw.purged_members (
    member_key text PRIMARY KEY,
    purged_at  timestamptz NOT NULL DEFAULT now()
);
