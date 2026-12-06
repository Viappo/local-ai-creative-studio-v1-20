-- v1.33 Regia unica: richieste in italiano -> piano di modifiche su tutti gli studi -> anteprima -> conferma.
CREATE TABLE IF NOT EXISTS director_messages(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN('user','assistant')),
  content TEXT NOT NULL,
  plan_id TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_director_messages ON director_messages(project_id, created_at);

CREATE TABLE IF NOT EXISTS director_plans(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  request TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  planner TEXT NOT NULL DEFAULT 'llm',
  actions_json TEXT NOT NULL DEFAULT '[]',
  notes_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'proposed'
    CHECK(status IN('proposed','question','queued','running','applied','partial','failed','discarded','undone')),
  job_id TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  applied_at TEXT,
  undone_at TEXT,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_director_plans ON director_plans(project_id, created_at);
