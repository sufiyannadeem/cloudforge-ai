-- Fixed cardinality, shared across frontend/project replicas. No raw IP retention.
CREATE TABLE auth_login_admission (
    bucket integer PRIMARY KEY CHECK (bucket BETWEEN 0 AND 4096),
    attempts integer NOT NULL CHECK (attempts BETWEEN 0 AND 120),
    reset_at timestamptz NOT NULL
);
REVOKE ALL ON auth_login_admission FROM PUBLIC;
