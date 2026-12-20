-- 1.42: regia dei personaggi nella vignetta (chi e in scena e dove): disegno per aree e code dei balloon verso chi parla
CREATE TABLE IF NOT EXISTS comic_panel_staging(panel_id TEXT PRIMARY KEY,staging_json TEXT NOT NULL DEFAULT '[]',updated_at TEXT NOT NULL,FOREIGN KEY(panel_id) REFERENCES comic_panels(id) ON DELETE CASCADE);
