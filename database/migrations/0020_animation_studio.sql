-- v1.27 (P6 Animazione): model sheet, espressioni, pose, bocche, stile e palette bloccati, background bible,
-- keyframe, livelli di composizione con animazione, lip sync, animatic.
CREATE TABLE IF NOT EXISTS anim_style(
  project_id TEXT PRIMARY KEY,
  style_prompt TEXT NOT NULL DEFAULT '',
  negative_prompt TEXT NOT NULL DEFAULT '',
  style_locked INTEGER NOT NULL DEFAULT 0,
  palette_json TEXT NOT NULL DEFAULT '[]',
  palette_locked INTEGER NOT NULL DEFAULT 0,
  palette_strength REAL NOT NULL DEFAULT 0.5,
  seed INTEGER,
  reference_asset_id TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS anim_sheets(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  kind TEXT NOT NULL,          -- view | expression | pose | mouth
  item TEXT NOT NULL,          -- front, side, back, three_quarter / happy... / walk... / A..X
  prompt TEXT NOT NULL DEFAULT '',
  asset_id TEXT,
  cutout_asset_id TEXT,
  seed INTEGER,
  status TEXT NOT NULL DEFAULT 'draft',
  approved INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(project_id, character_id, kind, item),
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_anim_sheets ON anim_sheets(project_id, character_id, kind);

CREATE TABLE IF NOT EXISTS anim_backgrounds(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  location TEXT NOT NULL DEFAULT '',
  time_of_day TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  prompt TEXT NOT NULL DEFAULT '',
  asset_id TEXT,
  seed INTEGER,
  status TEXT NOT NULL DEFAULT 'draft',
  approved INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_anim_bg ON anim_backgrounds(project_id);

CREATE TABLE IF NOT EXISTS anim_layers(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  shot_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL,
  type TEXT NOT NULL,          -- background | character | image | text
  asset_id TEXT,
  character_id TEXT,
  background_id TEXT,
  name TEXT NOT NULL DEFAULT '',
  params_json TEXT NOT NULL DEFAULT '{}',
  keys_json TEXT NOT NULL DEFAULT '[]',
  lipsync_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_anim_layers ON anim_layers(shot_id, ordinal);

CREATE TABLE IF NOT EXISTS anim_keyframes(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  shot_id TEXT NOT NULL,
  position TEXT NOT NULL,      -- start | end
  t REAL NOT NULL DEFAULT 0,
  asset_id TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(shot_id, position),
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
