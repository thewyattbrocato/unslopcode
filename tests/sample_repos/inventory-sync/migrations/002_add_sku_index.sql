CREATE INDEX idx_items_sku ON items (sku);
ALTER TABLE items ADD COLUMN updated_at int NOT NULL;
