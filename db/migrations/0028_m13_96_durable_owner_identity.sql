CREATE TABLE product_owners (
    id UUID PRIMARY KEY,
    auth_provider TEXT NOT NULL CHECK (auth_provider = 'github'),
    auth_subject TEXT NOT NULL CHECK (auth_subject ~ '^[1-9][0-9]*$'),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT product_owners_auth_identity_unique UNIQUE (auth_provider, auth_subject)
);

CREATE INDEX product_owners_active_auth_identity
    ON product_owners (auth_provider, auth_subject)
    WHERE is_active;

CREATE UNIQUE INDEX product_owners_singleton
    ON product_owners ((TRUE));
