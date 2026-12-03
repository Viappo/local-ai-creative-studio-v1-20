PRAGMA foreign_keys=ON;
ALTER TABLE review_notes ADD COLUMN priority INTEGER NOT NULL DEFAULT 100;
ALTER TABLE review_notes ADD COLUMN category TEXT NOT NULL DEFAULT 'general';
ALTER TABLE review_notes ADD COLUMN page_id TEXT;
ALTER TABLE review_notes ADD COLUMN panel_id TEXT;
CREATE INDEX IF NOT EXISTS idx_review_notes_filter ON review_notes(project_id,status,category,priority,created_at);
INSERT OR IGNORE INTO schema_migrations VALUES(11,'review_filters',strftime('%Y-%m-%dT%H:%M:%fZ','now'));
