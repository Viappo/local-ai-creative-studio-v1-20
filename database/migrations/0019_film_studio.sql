-- v1.26 (P5 Film e video): sceneggiatura, shot planner esteso, storyboard, i2v e video da riferimento,
-- proxy di montaggio, QC del master video.
CREATE TABLE IF NOT EXISTS screenplay_scenes(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  node_id TEXT,
  ordinal INTEGER NOT NULL,
  int_ext TEXT NOT NULL DEFAULT 'INT.',
  location TEXT NOT NULL DEFAULT '',
  time_of_day TEXT NOT NULL DEFAULT 'GIORNO',
  synopsis TEXT NOT NULL DEFAULT '',
  elements_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_screenplay ON screenplay_scenes(project_id, ordinal);

ALTER TABLE video_shots ADD COLUMN screenplay_id TEXT;
ALTER TABLE video_shots ADD COLUMN shot_size TEXT NOT NULL DEFAULT 'MS';
ALTER TABLE video_shots ADD COLUMN angle TEXT NOT NULL DEFAULT 'eye';
ALTER TABLE video_shots ADD COLUMN movement TEXT NOT NULL DEFAULT 'static';
ALTER TABLE video_shots ADD COLUMN lens TEXT NOT NULL DEFAULT '35mm';
ALTER TABLE video_shots ADD COLUMN duration_s REAL NOT NULL DEFAULT 3;
ALTER TABLE video_shots ADD COLUMN description TEXT NOT NULL DEFAULT '';
ALTER TABLE video_shots ADD COLUMN dialogue TEXT NOT NULL DEFAULT '';
ALTER TABLE video_shots ADD COLUMN mode TEXT NOT NULL DEFAULT 't2v';
ALTER TABLE video_shots ADD COLUMN keyframe_asset_id TEXT;
ALTER TABLE video_shots ADD COLUMN reference_asset_id TEXT;
ALTER TABLE video_shots ADD COLUMN storyboard_asset_id TEXT;
ALTER TABLE video_shots ADD COLUMN transition TEXT NOT NULL DEFAULT 'cut';
ALTER TABLE video_shots ADD COLUMN transition_s REAL NOT NULL DEFAULT 0.5;
ALTER TABLE video_shots ADD COLUMN notes TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS media_proxies(
  asset_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  path TEXT NOT NULL,
  width INTEGER,
  height INTEGER,
  duration_s REAL,
  filmstrip_path TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS video_qc(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  deliverable_id TEXT,
  preset TEXT NOT NULL,
  status TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
