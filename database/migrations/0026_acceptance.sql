-- v1.34 Collaudo di accettazione (P12): banchi di prova, scenari E2E, rapporti locali e importati.
CREATE TABLE IF NOT EXISTS acceptance_runs(
  id TEXT PRIMARY KEY,
  bench TEXT NOT NULL,
  origin TEXT NOT NULL DEFAULT 'local' CHECK(origin IN('local','imported')),
  version TEXT NOT NULL,
  machine_json TEXT NOT NULL DEFAULT '{}',
  fingerprint TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN('open','closed')),
  note TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL,
  finished_at TEXT,
  steps_data_json TEXT NOT NULL DEFAULT '{}',
  last_job TEXT,
  last_report TEXT,
  report_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_acceptance_runs ON acceptance_runs(bench, started_at);

CREATE TABLE IF NOT EXISTS acceptance_results(
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  scenario TEXT NOT NULL,
  required INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK(status IN('pending','queued','running','passed','failed','blocked','declared','skipped')),
  message TEXT NOT NULL DEFAULT '',
  seconds REAL,
  metrics_json TEXT NOT NULL DEFAULT '{}',
  outputs_json TEXT NOT NULL DEFAULT '[]',
  steps_json TEXT NOT NULL DEFAULT '[]',
  review TEXT CHECK(review IS NULL OR review IN('approved','rejected')),
  review_note TEXT NOT NULL DEFAULT '',
  started_at TEXT,
  finished_at TEXT,
  UNIQUE(run_id, scenario),
  FOREIGN KEY(run_id) REFERENCES acceptance_runs(id) ON DELETE CASCADE
);

-- progetti di prova creati dal collaudo (restano per il giudizio finche non si eliminano)
CREATE TABLE IF NOT EXISTS acceptance_projects(
  run_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  PRIMARY KEY(run_id, project_id),
  FOREIGN KEY(run_id) REFERENCES acceptance_runs(id) ON DELETE CASCADE,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

-- progetti condivisi tra scenari (il fumetto per le dipendenze, il film per la regia)
CREATE TABLE IF NOT EXISTS acceptance_shared(
  run_id TEXT NOT NULL,
  key TEXT NOT NULL,
  project_id TEXT NOT NULL,
  PRIMARY KEY(run_id, key),
  FOREIGN KEY(run_id) REFERENCES acceptance_runs(id) ON DELETE CASCADE,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
