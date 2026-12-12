package main

// Versioni estratte in cartelle diverse.
//
// "Estrai tutto" di Windows crea ogni volta una cartella nuova con il nome dello zip, mentre il collegamento sul
// desktop continua ad aprire la cartella della versione installata la prima volta. Ad ogni avvio il launcher cerca
// la versione piu recente tra la cartella da cui parte, le cartelle vicine e quella registrata in install.json, poi
// fa puntare a quella install.json e i collegamenti (Desktop e menu Start). Se la piu recente non e quella in
// esecuzione, lo scrive in logs/versions.json: l'app lo mostra e chiede di riaprire lo Studio.

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

type appVersion struct {
	Root    string `json:"root"`
	Version string `json:"version"`
}

// versionKey trasforma "1.36.8" in numeri confrontabili; le parti non numeriche valgono 0.
func versionKey(v string) []int {
	out := []int{}
	for _, p := range strings.Split(strings.TrimSpace(v), ".") {
		n, err := strconv.Atoi(strings.TrimLeft(p, "vV"))
		if err != nil {
			n = 0
		}
		out = append(out, n)
	}
	return out
}

func versionNewer(a, b string) bool {
	ka, kb := versionKey(a), versionKey(b)
	for i := 0; i < len(ka) || i < len(kb); i++ {
		x, y := 0, 0
		if i < len(ka) {
			x = ka[i]
		}
		if i < len(kb) {
			y = kb[i]
		}
		if x != y {
			return x > y
		}
	}
	return false
}

// readAppVersion restituisce la versione se dir contiene uno Studio completo.
func readAppVersion(dir string) (string, bool) {
	if _, err := os.Stat(filepath.Join(dir, "backend", "app", "main.py")); err != nil {
		return "", false
	}
	if _, err := os.Stat(filepath.Join(dir, "bin", "StudioLauncher.exe")); err != nil {
		if _, err2 := os.Stat(filepath.Join(dir, "bin", "StudioLauncher")); err2 != nil {
			return "", false
		}
	}
	b, err := os.ReadFile(filepath.Join(dir, "VERSION"))
	if err != nil {
		return "", false
	}
	return strings.TrimSpace(string(b)), true
}

func subdirs(dir string) []string {
	ents, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	out := []string{}
	for _, e := range ents {
		if e.IsDir() && !strings.HasPrefix(e.Name(), ".") && len(out) < 200 {
			out = append(out, filepath.Join(dir, e.Name()))
		}
	}
	return out
}

// candidateRoots: la cartella corrente, quella registrata e le cartelle vicine fino a due livelli
// (zip estratto in "Agente Artistico\Local_AI_Creative_Studio_1.36.8\Local_AI_Creative_Studio").
func candidateRoots(root, registered string) []string {
	seen := map[string]bool{}
	out := []string{}
	add := func(d string) {
		if d == "" {
			return
		}
		k := strings.ToLower(filepath.Clean(d))
		if !seen[k] {
			seen[k] = true
			out = append(out, filepath.Clean(d))
		}
	}
	add(root)
	add(registered)
	for _, base := range []string{root, registered} {
		if base == "" {
			continue
		}
		parent := filepath.Dir(base)
		// anche dentro la cartella stessa: zip nuovo estratto in una sottocartella di quella vecchia
		for _, top := range []string{base, parent, filepath.Dir(parent)} {
			for _, d := range subdirs(top) {
				add(d)
				for _, dd := range subdirs(d) {
					add(dd)
				}
			}
		}
	}
	return out
}

// newestApp trova la versione piu recente; a parita vince la cartella in esecuzione.
func newestApp(root, registered string) appVersion {
	best := appVersion{Root: root, Version: version}
	for _, d := range candidateRoots(root, registered) {
		v, ok := readAppVersion(d)
		if ok && versionNewer(v, best.Version) {
			best = appVersion{Root: d, Version: v}
		}
	}
	return best
}

func readInstallInfo() map[string]any {
	info := map[string]any{}
	_ = loadJSON(filepath.Join(home, "install.json"), &info)
	return info
}

// syncInstall fa puntare install.json e i collegamenti alla versione piu recente e scrive logs/versions.json.
func syncInstall() {
	info := readInstallInfo()
	registered, _ := info["app_root"].(string)
	best := newestApp(appRoot, registered)
	status := map[string]any{
		"running":         appVersion{Root: appRoot, Version: version},
		"newest":          best,
		"newer_available": !strings.EqualFold(filepath.Clean(best.Root), filepath.Clean(appRoot)),
		"checked_at":      ts(time.Now()),
	}
	if b, err := json.MarshalIndent(status, "", "  "); err == nil {
		_ = os.WriteFile(filepath.Join(logsDir, "versions.json"), b, 0o644)
	}
	if registered != "" && strings.EqualFold(filepath.Clean(registered), filepath.Clean(best.Root)) {
		return // gia a posto
	}
	info["app_root"] = best.Root
	info["version"] = best.Version
	info["updated_at"] = time.Now().Format("2006-01-02T15:04:05")
	if b, err := json.MarshalIndent(info, "", "  "); err == nil {
		_ = os.WriteFile(filepath.Join(home, "install.json"), b, 0o644)
	}
	event("Studio %s in %s: install.json e collegamenti aggiornati (prima: %s)", best.Version, best.Root, registered)
	repointShortcuts(best.Root)
}

// repointShortcuts riscrive i collegamenti "Local AI Creative Studio" (come New-Shortcuts dell'installazione).
func repointShortcuts(root string) {
	if runtime.GOOS != "windows" {
		return
	}
	target := filepath.Join(root, "bin", "LACS.exe")
	if _, err := os.Stat(target); err != nil {
		target = filepath.Join(root, "bin", "StudioLauncher.exe")
	}
	q := func(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }
	script := "$ErrorActionPreference='SilentlyContinue';$s=New-Object -ComObject WScript.Shell;" +
		"$p=Join-Path ([Environment]::GetFolderPath('Programs')) 'Local AI Creative Studio';" +
		"foreach($d in @([Environment]::GetFolderPath('Desktop'),$p)){" +
		"New-Item -ItemType Directory -Force -Path $d|Out-Null;" +
		"$l=$s.CreateShortcut((Join-Path $d 'Local AI Creative Studio.lnk'));" +
		"$l.TargetPath=" + q(target) + ";$l.WorkingDirectory=" + q(filepath.Join(root, "bin")) + ";" +
		"$l.IconLocation=" + q(target+",0") + ";$l.Description='Workstation creativa AI locale';$l.Save()}"
	cmd := exec.Command("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script)
	hideWindow(cmd)
	if err := cmd.Run(); err != nil {
		logger.Printf("collegamenti non aggiornati: %v", err)
	}
}
