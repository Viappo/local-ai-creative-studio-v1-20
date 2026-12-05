-- v1.29 (P7 Videogioco): GDD, entita di gioco (NPC, oggetti, nemici, quest, dialoghi, livelli) e ritratti.
CREATE TABLE IF NOT EXISTS game_design(
  project_id TEXT PRIMARY KEY,
  template TEXT NOT NULL DEFAULT 'visual_novel',
  data_json TEXT NOT NULL DEFAULT '{}',
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS game_entities(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  kind TEXT NOT NULL,             -- npc | item | enemy | quest | dialogue | level
  name TEXT NOT NULL,
  ordinal INTEGER NOT NULL DEFAULT 0,
  data_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_game_entities ON game_entities(project_id, kind, ordinal);

CREATE TABLE IF NOT EXISTS game_portraits(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  expression TEXT NOT NULL DEFAULT 'neutral',
  asset_id TEXT,
  raw_asset_id TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(project_id, character_id, expression),
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
