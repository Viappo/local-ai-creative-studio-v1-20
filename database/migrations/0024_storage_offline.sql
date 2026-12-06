-- v1.32 (P11 Storage Manager, offline e backup): spostamenti di dati, verifiche offline, prove di ripristino.
CREATE TABLE IF NOT EXISTS storage_tasks(
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,              -- categoria di dati (assets, exports, backups, cache, models, logs, tools)
  action TEXT NOT NULL,            -- move | relink | check
  source TEXT NOT NULL DEFAULT '',
  dest TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,            -- running | done | failed
  progress REAL NOT NULL DEFAULT 0,
  files_done INTEGER NOT NULL DEFAULT 0,
  files_total INTEGER NOT NULL DEFAULT 0,
  bytes_done INTEGER NOT NULL DEFAULT 0,
  bytes_total INTEGER NOT NULL DEFAULT 0,
  message TEXT NOT NULL DEFAULT '',
  error TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_tasks ON storage_tasks(kind, created_at);

CREATE TABLE IF NOT EXISTS offline_checks(
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  function TEXT NOT NULL,          -- chat | rag | book | comic | audio | music | video | animation | game | export | backup | restore
  status TEXT NOT NULL,            -- ok | not_available | failed
  message TEXT NOT NULL DEFAULT '',
  blocked_connections INTEGER NOT NULL DEFAULT 0,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_offline_checks ON offline_checks(run_id);

CREATE TABLE IF NOT EXISTS restore_tests(
  id TEXT PRIMARY KEY,
  backup_id TEXT NOT NULL,
  status TEXT NOT NULL,            -- ok | failed
  trigger TEXT NOT NULL DEFAULT 'manual', -- manual | scheduled
  details_json TEXT NOT NULL DEFAULT '{}',
  duration_s REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_restore_tests ON restore_tests(created_at);
