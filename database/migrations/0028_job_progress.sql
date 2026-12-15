-- 1.38: avanzamento dentro le fasi lunghe (inquadratura 5 di 24) e tempo stimato
ALTER TABLE jobs ADD COLUMN progress_note TEXT;
ALTER TABLE jobs ADD COLUMN progress_at TEXT;
