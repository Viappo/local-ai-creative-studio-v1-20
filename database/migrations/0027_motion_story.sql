-- 1.37: storia animata su ogni PC (fotogrammi animati, narrazione, musica, sottotitoli)
ALTER TABLE video_shots ADD COLUMN narration TEXT NOT NULL DEFAULT '';
ALTER TABLE video_shots ADD COLUMN narration_asset_id TEXT;
ALTER TABLE video_shots ADD COLUMN narration_s REAL NOT NULL DEFAULT 0;
