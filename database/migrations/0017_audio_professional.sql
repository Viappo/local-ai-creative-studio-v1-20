-- v1.24 (P3 Voce e audio): casting, clonazione con consenso, coerenza della voce, libreria suoni (SFX, Foley,
-- ambienze), cue sheet dalle scene, mixer multitraccia e QC audio.
ALTER TABLE voices ADD COLUMN language TEXT NOT NULL DEFAULT 'it';
ALTER TABLE voices ADD COLUMN reference_asset_id TEXT;
ALTER TABLE voices ADD COLUMN consent_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE voices ADD COLUMN style_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE voices ADD COLUMN profile_json TEXT NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS voice_auditions(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  character_id TEXT,
  label TEXT NOT NULL,
  engine TEXT NOT NULL,
  params_json TEXT NOT NULL DEFAULT '{}',
  text TEXT NOT NULL,
  asset_id TEXT,
  analysis_json TEXT NOT NULL DEFAULT '{}',
  chosen INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_voice_auditions ON voice_auditions(project_id, character_id);

CREATE TABLE IF NOT EXISTS sounds(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  category TEXT NOT NULL CHECK(category IN ('sfx','foley','ambience','music_bed','voice','other')),
  name TEXT NOT NULL,
  prompt TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]',
  duration REAL,
  seed INTEGER,
  loop INTEGER NOT NULL DEFAULT 0,
  asset_id TEXT,
  source TEXT NOT NULL DEFAULT 'generated',
  license TEXT NOT NULL DEFAULT '',
  qc_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'ready',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_sounds ON sounds(project_id, category);

CREATE TABLE IF NOT EXISTS sound_cues(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  node_id TEXT,
  ordinal INTEGER NOT NULL DEFAULT 0,
  category TEXT NOT NULL,
  description TEXT NOT NULL,
  prompt_en TEXT NOT NULL DEFAULT '',
  anchor_text TEXT NOT NULL DEFAULT '',
  duration REAL NOT NULL DEFAULT 4,
  sound_id TEXT,
  status TEXT NOT NULL DEFAULT 'planned',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_sound_cues ON sound_cues(project_id, node_id, ordinal);

CREATE TABLE IF NOT EXISTS mix_sessions(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  preset TEXT NOT NULL DEFAULT 'podcast',
  master_gain_db REAL NOT NULL DEFAULT 0,
  duck_db REAL NOT NULL DEFAULT -12,
  settings_json TEXT NOT NULL DEFAULT '{}',
  last_render_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS mix_tracks(
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('voice','music','sfx','foley','ambience','other')),
  ordinal INTEGER NOT NULL DEFAULT 0,
  gain_db REAL NOT NULL DEFAULT 0,
  pan REAL NOT NULL DEFAULT 0,
  mute INTEGER NOT NULL DEFAULT 0,
  solo INTEGER NOT NULL DEFAULT 0,
  duck INTEGER NOT NULL DEFAULT 0,
  eq_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(session_id) REFERENCES mix_sessions(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS mix_clips(
  id TEXT PRIMARY KEY,
  track_id TEXT NOT NULL,
  asset_id TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  start_s REAL NOT NULL DEFAULT 0,
  offset_s REAL NOT NULL DEFAULT 0,
  duration_s REAL,
  gain_db REAL NOT NULL DEFAULT 0,
  fade_in_s REAL NOT NULL DEFAULT 0,
  fade_out_s REAL NOT NULL DEFAULT 0,
  loop INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY(track_id) REFERENCES mix_tracks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_mix_clips ON mix_clips(track_id, start_s);

CREATE TABLE IF NOT EXISTS audio_qc(
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  subject_type TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  preset TEXT NOT NULL,
  status TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_audio_qc ON audio_qc(project_id, subject_type, subject_id);
