"""Append-only synthetic audit events for the disposable PostgreSQL preview.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE audit_events (
      id uuid PRIMARY KEY,
      occurred_at timestamptz NOT NULL,
      actor_id text NOT NULL CHECK (actor_id ~ '^[A-Za-z0-9_-]{1,128}$'),
      actor_roles text[] NOT NULL CHECK (
        actor_roles <@ ARRAY['OWNER','OPERATIONS_MANAGER','BOOKKEEPER',
                             'FIELD_LEAD','FIELD_EMPLOYEE','SYSTEM_ADMIN']::text[]),
      request_id uuid NOT NULL,
      action text NOT NULL CHECK (length(action) BETWEEN 1 AND 80
        AND action ~ '^[a-z]+(\\.[a-z_]+)*$'),
      resource_type text NOT NULL CHECK (length(resource_type) BETWEEN 1 AND 40
        AND resource_type ~ '^[a-z_]+$'),
      resource_id text NOT NULL CHECK (
        resource_id IN ('', 'invalid-id') OR
        resource_id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
      outcome text NOT NULL CHECK (outcome IN ('AUTHORIZED','DENIED','SUCCEEDED')),
      transaction_id bigint NOT NULL DEFAULT txid_current()
    );
    CREATE INDEX audit_events_actor_time_idx ON audit_events(actor_id, occurred_at);
    CREATE INDEX audit_events_request_idx ON audit_events(request_id);

    CREATE FUNCTION reject_audit_event_change() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      RAISE EXCEPTION 'audit events are append-only';
    END;
    $$;
    CREATE TRIGGER audit_events_no_update_delete
      BEFORE UPDATE OR DELETE ON audit_events
      FOR EACH ROW EXECUTE FUNCTION reject_audit_event_change();
    CREATE TRIGGER audit_events_no_truncate
      BEFORE TRUNCATE ON audit_events
      FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_event_change();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE audit_events;
    DROP FUNCTION reject_audit_event_change();
    """)
