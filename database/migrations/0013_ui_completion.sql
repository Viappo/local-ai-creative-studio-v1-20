PRAGMA foreign_keys=ON;
ALTER TABLE agent_definitions ADD COLUMN auto_execute INTEGER NOT NULL DEFAULT 0;
ALTER TABLE agent_definitions ADD COLUMN permission_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE chat_sessions ADD COLUMN selected_agent TEXT;
ALTER TABLE asset_collections ADD COLUMN color TEXT NOT NULL DEFAULT '#35cfff';
CREATE INDEX IF NOT EXISTS idx_asset_collections_project ON asset_collections(project_id,name);
INSERT OR IGNORE INTO schema_migrations VALUES(13,'ui_completion',strftime('%Y-%m-%dT%H:%M:%fZ','now'));
