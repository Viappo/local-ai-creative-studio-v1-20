-- v1.21: registro esecuzioni provider, Voice Registry, take, dizionario pronunce,
-- libreria musicale, riprese video. Applicata in transazione dal runner.
CREATE TABLE IF NOT EXISTS provider_runs(
  id TEXT PRIMARY KEY,
  project_id TEXT,
  provider TEXT NOT NULL,
  capability TEXT,
  model TEXT,
  params_json TEXT NOT NULL DEFAULT '{}',
  seed INTEGER,
  status TEXT NOT NULL,
  outputs_json TEXT,
  error TEXT,
  log TEXT,
  license TEXT,
  duration_s REAL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_provider_runs_project ON provider_runs(project_id,started_at);

CREATE TABLE IF NOT EXISTS voices(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  character_id TEXT,
  name TEXT NOT NULL,
  engine TEXT NOT NULL DEFAULT 'piper',
  voice_model TEXT NOT NULL,
  speaker INTEGER,
  length_scale REAL NOT NULL DEFAULT 1.0,
  noise_scale REAL,
  noise_w REAL,
  sentence_silence REAL NOT NULL DEFAULT 0.3,
  notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  UNIQUE(project_id,name)
);
CREATE TABLE IF NOT EXISTS voice_takes(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  voice_id TEXT NOT NULL,
  node_id TEXT,
  take_no INTEGER NOT NULL,
  text TEXT NOT NULL,
  asset_id TEXT,
  qc_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  FOREIGN KEY(voice_id) REFERENCES voices(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_voice_takes ON voice_takes(project_id,node_id,take_no);
CREATE TABLE IF NOT EXISTS pronunciations(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  term TEXT NOT NULL,
  spoken TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  UNIQUE(project_id,term)
);

CREATE TABLE IF NOT EXISTS music_tracks(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  title TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'simple',
  prompt TEXT NOT NULL DEFAULT '',
  style TEXT NOT NULL DEFAULT '',
  lyrics TEXT NOT NULL DEFAULT '',
  instrumental INTEGER NOT NULL DEFAULT 0,
  duration REAL NOT NULL DEFAULT 60,
  seed INTEGER,
  params_json TEXT NOT NULL DEFAULT '{}',
  asset_id TEXT,
  parent_id TEXT,
  operation TEXT NOT NULL DEFAULT 'create',
  status TEXT NOT NULL DEFAULT 'draft',
  qc_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  FOREIGN KEY(parent_id) REFERENCES music_tracks(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_music_tracks ON music_tracks(project_id,created_at);

CREATE TABLE IF NOT EXISTS video_shots(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  node_id TEXT,
  ordinal INTEGER NOT NULL,
  prompt TEXT NOT NULL,
  negative_prompt TEXT NOT NULL DEFAULT '',
  seed INTEGER,
  width INTEGER NOT NULL DEFAULT 832,
  height INTEGER NOT NULL DEFAULT 480,
  frames INTEGER NOT NULL DEFAULT 33,
  fps INTEGER NOT NULL DEFAULT 16,
  asset_id TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_video_shots ON video_shots(project_id,ordinal);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status,priority,created_at);
CREATE INDEX IF NOT EXISTS idx_dependencies_target ON dependencies(target_type,target_id);
