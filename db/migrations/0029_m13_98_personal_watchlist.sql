CREATE TABLE personal_watchlist (
    owner_id UUID NOT NULL REFERENCES product_owners(id) ON DELETE RESTRICT,
    fixture_id UUID NOT NULL REFERENCES fixtures(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT personal_watchlist_owner_fixture_key PRIMARY KEY (owner_id, fixture_id)
);

CREATE INDEX personal_watchlist_owner_saved_order
    ON personal_watchlist (owner_id, created_at DESC, fixture_id DESC);
