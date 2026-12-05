-- v1.23 (P2 Fumetto): impostazioni editoriali del fumetto e risultati del QA visivo.
CREATE TABLE IF NOT EXISTS comic_meta(
  project_id TEXT PRIMARY KEY,
  format TEXT NOT NULL DEFAULT 'us_comic',
  reading_direction TEXT NOT NULL DEFAULT 'ltr',
  bleed_mm REAL NOT NULL DEFAULT 3.0,
  safe_mm REAL NOT NULL DEFAULT 6.0,
  gutter_mm REAL NOT NULL DEFAULT 4.0,
  border_mm REAL NOT NULL DEFAULT 0.6,
  dpi INTEGER NOT NULL DEFAULT 300,
  lettering_font TEXT NOT NULL DEFAULT 'ComicNeue',
  uppercase INTEGER NOT NULL DEFAULT 1,
  page_numbers INTEGER NOT NULL DEFAULT 1,
  color_mode TEXT NOT NULL DEFAULT 'rgb',
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS visual_qa(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  page_id TEXT,
  panel_id TEXT,
  check_type TEXT NOT NULL,
  status TEXT NOT NULL,
  score REAL,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_visual_qa ON visual_qa(project_id, page_id, created_at);
