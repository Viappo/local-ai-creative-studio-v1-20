-- 1.43: descrizione del movimento (inglese) per i modelli video, scritta una volta per inquadratura
CREATE TABLE IF NOT EXISTS shot_motion_prompts(shot_id TEXT PRIMARY KEY,text TEXT NOT NULL,src TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,FOREIGN KEY(shot_id) REFERENCES video_shots(id) ON DELETE CASCADE);
