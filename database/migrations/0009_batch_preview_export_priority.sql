PRAGMA foreign_keys=ON;
ALTER TABLE comic_batch_runs ADD COLUMN priority INTEGER NOT NULL DEFAULT 100;
ALTER TABLE comic_batch_items ADD COLUMN priority INTEGER NOT NULL DEFAULT 100;
ALTER TABLE comic_batch_items ADD COLUMN preview_asset_id TEXT;
CREATE INDEX IF NOT EXISTS idx_comic_batch_priority ON comic_batch_runs(status,priority,created_at);
CREATE INDEX IF NOT EXISTS idx_comic_batch_item_priority ON comic_batch_items(batch_id,status,priority,ordinal);
INSERT OR IGNORE INTO schema_migrations VALUES(9,'batch_preview_export_priority',strftime('%Y-%m-%dT%H:%M:%fZ','now'));
