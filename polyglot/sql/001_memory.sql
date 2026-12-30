BEGIN;
CREATE SCHEMA IF NOT EXISTS poi;
CREATE TABLE IF NOT EXISTS poi.memory_events (
 event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 namespace TEXT NOT NULL CHECK(length(namespace)>0),
 subject TEXT NOT NULL CHECK(length(subject)>0),
 event_type TEXT NOT NULL CHECK(event_type IN ('forge','invalidate','correct')),
 content_sha256 CHAR(64) NOT NULL CHECK(content_sha256 ~ '^[0-9a-f]{64}$'),
 predecessor_id BIGINT REFERENCES poi.memory_events(event_id),
 metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_events_lookup ON poi.memory_events(namespace,subject,event_id DESC);
CREATE OR REPLACE FUNCTION poi.reject_memory_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'PoI memory history is append-only'; END;
$$;
DROP TRIGGER IF EXISTS memory_events_immutable ON poi.memory_events;
CREATE TRIGGER memory_events_immutable BEFORE UPDATE OR DELETE ON poi.memory_events FOR EACH ROW EXECUTE FUNCTION poi.reject_memory_mutation();
COMMIT;
