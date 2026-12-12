package main

import (
	"encoding/json"
	"io"
	"log"
	"os"
	"path/filepath"
	"testing"
)

func fakeApp(t *testing.T, dir, v string) {
	t.Helper()
	for _, d := range []string{filepath.Join(dir, "backend", "app"), filepath.Join(dir, "bin")} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	_ = os.WriteFile(filepath.Join(dir, "backend", "app", "main.py"), []byte(""), 0o644)
	_ = os.WriteFile(filepath.Join(dir, "bin", "StudioLauncher.exe"), []byte(""), 0o644)
	_ = os.WriteFile(filepath.Join(dir, "VERSION"), []byte(v+"\n"), 0o644)
}

func TestVersionNewer(t *testing.T) {
	if !versionNewer("1.36.10", "1.36.9") || versionNewer("1.36.7", "1.36.7") || !versionNewer("2.0", "1.99.99") {
		t.Fatal("confronto versioni errato")
	}
}

// Il collegamento apre la 1.36.6 ("Estrai tutto" in cartelle separate); la 1.36.8 e estratta accanto, annidata.
func TestSyncInstallPointsToNewestExtracted(t *testing.T) {
	base := t.TempDir()
	old := filepath.Join(base, "Agente Artistico", "Local_AI_Creative_Studio_1.36.6", "Local_AI_Creative_Studio")
	newer := filepath.Join(base, "Agente Artistico", "Local_AI_Creative_Studio_1.36.8", "Local_AI_Creative_Studio")
	fakeApp(t, old, "1.36.6")
	fakeApp(t, newer, "1.36.8")
	home = filepath.Join(base, "home")
	logsDir = filepath.Join(home, "logs")
	_ = os.MkdirAll(logsDir, 0o755)
	logger = log.New(io.Discard, "", 0)
	_ = os.WriteFile(filepath.Join(home, "install.json"), []byte(`{"app_root":`+jsonQ(old)+`,"profiles":["COMIC"]}`), 0o644)
	appRoot, version = old, "1.36.6"

	syncInstall()

	var info map[string]any
	if err := loadJSON(filepath.Join(home, "install.json"), &info); err != nil {
		t.Fatal(err)
	}
	if info["app_root"] != newer || info["version"] != "1.36.8" || info["profiles"] == nil {
		t.Fatalf("install.json non aggiornato: %v", info)
	}
	var st struct {
		Newer  bool       `json:"newer_available"`
		Newest appVersion `json:"newest"`
	}
	if err := loadJSON(filepath.Join(logsDir, "versions.json"), &st); err != nil || !st.Newer || st.Newest.Version != "1.36.8" {
		t.Fatalf("versions.json errato: %+v %v", st, err)
	}

	// avviata dalla cartella nuova: nessun avviso, install.json resta sulla nuova
	appRoot, version = newer, "1.36.8"
	syncInstall()
	if err := loadJSON(filepath.Join(logsDir, "versions.json"), &st); err != nil || st.Newer {
		t.Fatalf("avviso inatteso: %+v", st)
	}
}

func jsonQ(s string) string { b, _ := json.Marshal(s); return string(b) }

// Zip nuovo estratto dentro la cartella della versione vecchia (Agente Artistico\Local_AI_Creative_Studio_1.36.8\...).
func TestNewestAppNestedInsideOld(t *testing.T) {
	base := t.TempDir()
	old := filepath.Join(base, "Agente Artistico")
	newer := filepath.Join(old, "Local_AI_Creative_Studio_1.36.8", "Local_AI_Creative_Studio")
	fakeApp(t, old, "1.36.6")
	fakeApp(t, newer, "1.36.8")
	version = "1.36.6"
	if got := newestApp(old, old); got.Root != newer || got.Version != "1.36.8" {
		t.Fatalf("versione nuova non trovata: %+v", got)
	}
}
