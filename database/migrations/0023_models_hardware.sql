-- v1.30 (P9 Model Manager e Hardware Compatibility Manager): operazioni sui modelli e collaudi dell'hardware.
CREATE TABLE IF NOT EXISTS model_tasks(
  id TEXT PRIMARY KEY,
  component TEXT NOT NULL,
  action TEXT NOT NULL,            -- install | update | verify | remove
  status TEXT NOT NULL,            -- queued | running | done | failed
  progress REAL NOT NULL DEFAULT 0,
  bytes_done INTEGER NOT NULL DEFAULT 0,
  bytes_total INTEGER NOT NULL DEFAULT 0,
  message TEXT NOT NULL DEFAULT '',
  error TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_model_tasks ON model_tasks(component, created_at);

CREATE TABLE IF NOT EXISTS hardware_benchmarks(
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  machine_json TEXT NOT NULL DEFAULT '{}',
  test TEXT NOT NULL,
  status TEXT NOT NULL,            -- passed | failed | skipped
  value REAL,
  unit TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_benchmarks ON hardware_benchmarks(fingerprint, test, created_at);
