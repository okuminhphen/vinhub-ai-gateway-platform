ALTER TABLE providers ADD COLUMN verified_at timestamptz;
ALTER TABLE models ADD COLUMN verified_at timestamptz;
