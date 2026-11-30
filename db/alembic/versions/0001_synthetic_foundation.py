"""Customer, property, job, and draft estimate foundation.

Revision ID: 0001
Revises:
Validated against a disposable PostgreSQL 14 cluster; no business data.
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE customers (
      id uuid PRIMARY KEY,
      name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
      email text NOT NULL DEFAULT '' CHECK (length(email) <= 254),
      phone text NOT NULL DEFAULT '' CHECK (length(phone) <= 40),
      version integer NOT NULL DEFAULT 1 CHECK (version > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX customers_email_lower_idx ON customers (lower(email)) WHERE email <> '';
    CREATE UNIQUE INDEX customers_phone_idx ON customers (phone) WHERE phone <> '';

    CREATE TABLE properties (
      id uuid PRIMARY KEY,
      customer_id uuid NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
      address text NOT NULL CHECK (length(trim(address)) BETWEEN 1 AND 300),
      version integer NOT NULL DEFAULT 1 CHECK (version > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (id, customer_id)
    );
    CREATE INDEX properties_customer_idx ON properties(customer_id);
    CREATE UNIQUE INDEX properties_customer_address_lower_idx
      ON properties(customer_id, lower(address));

    CREATE SEQUENCE synthetic_job_number_seq;
    CREATE SEQUENCE synthetic_estimate_number_seq;

    CREATE TABLE jobs (
      id uuid PRIMARY KEY,
      job_number text NOT NULL UNIQUE,
      customer_id uuid NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
      property_id uuid NOT NULL,
      category text NOT NULL CHECK (category IN ('HVAC','PLUMBING','BOILER','MECHANICAL')),
      scope_summary text NOT NULL CHECK (length(trim(scope_summary)) BETWEEN 1 AND 500),
      status text NOT NULL DEFAULT 'NEW_INQUIRY' CHECK (status = 'NEW_INQUIRY'),
      version integer NOT NULL DEFAULT 1 CHECK (version > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY (property_id, customer_id) REFERENCES properties(id, customer_id)
        ON DELETE RESTRICT
    );
    CREATE INDEX jobs_customer_idx ON jobs(customer_id);
    CREATE INDEX jobs_property_idx ON jobs(property_id);

    CREATE TABLE estimates (
      id uuid PRIMARY KEY,
      job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
      estimate_number text NOT NULL UNIQUE,
      current_revision_id uuid NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX estimates_job_idx ON estimates(job_id);

    CREATE TABLE estimate_revisions (
      id uuid PRIMARY KEY,
      estimate_id uuid NOT NULL REFERENCES estimates(id) ON DELETE RESTRICT,
      revision_no integer NOT NULL CHECK (revision_no > 0),
      scope text NOT NULL DEFAULT '' CHECK (length(scope) <= 3000),
      state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN ('DRAFT','SUPERSEDED')),
      policy_version text,
      policy_method text CHECK (policy_method IN ('MARKUP','TARGET_GROSS_MARGIN')),
      policy_rate numeric(9,6),
      contingency_rate numeric(9,6),
      overhead_rate numeric(9,6),
      tax_mode text NOT NULL DEFAULT 'UNDETERMINED' CHECK (tax_mode = 'UNDETERMINED'),
      policy_confirmed boolean NOT NULL DEFAULT false CHECK (policy_confirmed = false),
      CHECK (policy_rate IS NULL OR
        ((policy_method = 'MARKUP' AND policy_rate BETWEEN 0 AND 10)
          OR (policy_method = 'TARGET_GROSS_MARGIN' AND policy_rate >= 0 AND policy_rate < 1))),
      CHECK (contingency_rate IS NULL OR contingency_rate BETWEEN 0 AND 1),
      CHECK (overhead_rate IS NULL OR overhead_rate BETWEEN 0 AND 1),
      CHECK ((policy_version IS NULL AND policy_method IS NULL AND policy_rate IS NULL
              AND contingency_rate IS NULL AND overhead_rate IS NULL)
          OR (policy_version IS NOT NULL AND length(trim(policy_version)) BETWEEN 1 AND 80
              AND policy_method IS NOT NULL AND policy_rate IS NOT NULL
              AND contingency_rate IS NOT NULL AND overhead_rate IS NOT NULL)),
      version integer NOT NULL DEFAULT 1 CHECK (version > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (estimate_id, revision_no),
      UNIQUE (id, estimate_id)
    );
    CREATE INDEX estimate_revisions_estimate_idx ON estimate_revisions(estimate_id);
    ALTER TABLE estimates ADD CONSTRAINT current_revision_same_estimate_fk
      FOREIGN KEY (current_revision_id, id)
      REFERENCES estimate_revisions(id, estimate_id)
      DEFERRABLE INITIALLY DEFERRED;

    CREATE TABLE estimate_line_items (
      id uuid PRIMARY KEY,
      revision_id uuid NOT NULL REFERENCES estimate_revisions(id) ON DELETE RESTRICT,
      position integer NOT NULL CHECK (position >= 0),
      category text NOT NULL CHECK (category IN
        ('LABOR','MATERIAL','EQUIPMENT','SUBCONTRACT','PERMIT','OTHER')),
      description text NOT NULL CHECK (length(trim(description)) BETWEEN 1 AND 500),
      quantity numeric(18,4) NOT NULL CHECK (quantity > 0 AND quantity <= 100000),
      unit_cost numeric(18,4) NOT NULL CHECK (unit_cost >= 0 AND unit_cost <= 1000000),
      labor_base_rate numeric(18,4),
      labor_burden_amount numeric(18,4),
      source_note text NOT NULL DEFAULT '' CHECK (length(source_note) <= 500),
      UNIQUE (revision_id, position),
      CHECK (category <> 'LABOR' OR
        (labor_base_rate IS NOT NULL AND labor_burden_amount IS NOT NULL
         AND labor_base_rate >= 0 AND labor_burden_amount >= 0
         AND labor_base_rate + labor_burden_amount = unit_cost)),
      CHECK (category = 'LABOR' OR
        (labor_base_rate IS NULL AND labor_burden_amount IS NULL))
    );
    CREATE INDEX estimate_lines_revision_idx ON estimate_line_items(revision_id);
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE estimates DROP CONSTRAINT current_revision_same_estimate_fk;
    DROP TABLE estimate_line_items;
    DROP TABLE estimate_revisions;
    DROP TABLE estimates;
    DROP TABLE jobs;
    DROP TABLE properties;
    DROP TABLE customers;
    DROP SEQUENCE synthetic_estimate_number_seq;
    DROP SEQUENCE synthetic_job_number_seq;
    """)
