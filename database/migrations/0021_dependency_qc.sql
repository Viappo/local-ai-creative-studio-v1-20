-- v1.28 (P8 Dependency Engine e QC cross-media): invalidazione per aspetto, motivi e storico delle invalidazioni,
-- stato "da aggiornare" anche per elementi senza colonna di stato, storico dei controlli qualita.
ALTER TABLE dependencies ADD COLUMN aspect TEXT NOT NULL DEFAULT 'any';
CREATE INDEX IF NOT EXISTS idx_dependencies_source ON dependencies(project_id, source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_dependencies_target ON dependencies(project_id, target_type, target_id);

CREATE TABLE IF NOT EXISTS dependency_events(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_id TEXT NOT NULL,
  aspects_json TEXT NOT NULL DEFAULT '[]',
  reason TEXT NOT NULL DEFAULT '',
  summary_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_dep_events ON dependency_events(project_id, created_at);

CREATE TABLE IF NOT EXISTS stale_marks(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  source_type TEXT NOT NULL,
  source_id TEXT NOT NULL,
  event_id TEXT,
  rule TEXT NOT NULL DEFAULT 'regenerate',
  prev_status TEXT,
  reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  resolution TEXT,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_stale_open ON stale_marks(project_id, resolved_at, target_type, target_id);

CREATE TABLE IF NOT EXISTS quality_runs(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  passed INTEGER NOT NULL,
  summary_json TEXT NOT NULL DEFAULT '{}',
  checks_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_quality_runs ON quality_runs(project_id, created_at);
