-- v1.22 (P1 Libro): metadati editoriali, versioni dei capitoli, archi dei personaggi,
-- sottotrame, passate di revisione, copertine, report di preflight.
CREATE TABLE IF NOT EXISTS book_meta(
  project_id TEXT PRIMARY KEY,
  logline TEXT NOT NULL DEFAULT '',
  premise TEXT NOT NULL DEFAULT '',
  structure TEXT NOT NULL DEFAULT 'three_act',
  pov_mode TEXT NOT NULL DEFAULT 'third_limited',
  tense TEXT NOT NULL DEFAULT 'passato',
  target_words INTEGER NOT NULL DEFAULT 60000,
  audience TEXT NOT NULL DEFAULT 'adulti',
  genre TEXT NOT NULL DEFAULT '',
  subtitle TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  publisher TEXT NOT NULL DEFAULT '',
  isbn TEXT NOT NULL DEFAULT '',
  edition TEXT NOT NULL DEFAULT 'Prima edizione',
  copyright_text TEXT NOT NULL DEFAULT '',
  dedication TEXT NOT NULL DEFAULT '',
  synopsis TEXT NOT NULL DEFAULT '',
  trim_size TEXT NOT NULL DEFAULT '15x21',
  body_font_size REAL NOT NULL DEFAULT 11.0,
  paper TEXT NOT NULL DEFAULT 'cream',
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chapter_versions(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  words INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  FOREIGN KEY(node_id) REFERENCES narrative_nodes(id) ON DELETE CASCADE,
  UNIQUE(node_id, version)
);
CREATE INDEX IF NOT EXISTS idx_chapter_versions ON chapter_versions(node_id, version DESC);

CREATE TABLE IF NOT EXISTS character_arcs(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  start_state TEXT NOT NULL DEFAULT '',
  end_state TEXT NOT NULL DEFAULT '',
  arc TEXT NOT NULL DEFAULT '',
  beats_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  FOREIGN KEY(character_id) REFERENCES story_characters(id) ON DELETE CASCADE,
  UNIQUE(project_id, character_id)
);

CREATE TABLE IF NOT EXISTS subplots(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  chapters_json TEXT NOT NULL DEFAULT '[]',
  resolution_node_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
  UNIQUE(project_id, name)
);

CREATE TABLE IF NOT EXISTS edit_passes(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  node_id TEXT,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  base_version INTEGER,
  output_text TEXT,
  stats_json TEXT NOT NULL DEFAULT '{}',
  notes_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  decided_at TEXT,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_edit_passes ON edit_passes(project_id, node_id, created_at);

CREATE TABLE IF NOT EXISTS covers(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  settings_json TEXT NOT NULL DEFAULT '{}',
  art_asset_id TEXT,
  output_path TEXT,
  preflight_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
