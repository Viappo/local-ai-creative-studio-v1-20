-- v1.25 (P4 Music Create Studio): timeline per sezioni, Replace/Extend, stems e mix, analisi, preferiti.
ALTER TABLE music_tracks ADD COLUMN analysis_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE music_tracks ADD COLUMN stems_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE music_tracks ADD COLUMN mix_session_id TEXT;
ALTER TABLE music_tracks ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
ALTER TABLE music_tracks ADD COLUMN edit_json TEXT NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS music_sections(
  id TEXT PRIMARY KEY,
  track_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'other',
  label TEXT NOT NULL,
  start_s REAL NOT NULL,
  end_s REAL NOT NULL,
  lyrics TEXT NOT NULL DEFAULT '',
  style TEXT NOT NULL DEFAULT '',
  estimated INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  FOREIGN KEY(track_id) REFERENCES music_tracks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_music_sections ON music_sections(track_id, ordinal);
