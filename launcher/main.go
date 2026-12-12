// StudioLauncher: Process Supervisor di Local AI Creative Studio (sez. 24, P10).
//
// Avvia e sorveglia Ollama, ComfyUI, backend FastAPI e worker; controlla lo stato di salute,
// riavvia i processi caduti con backoff, scrive i log e alla chiusura arresta tutti i processi figli
// (anche in caso di chiusura della finestra o di crash del processo padre).
//
// Due modi d'uso:
//   - console (AVVIA.bat, diagnostica): finestra di testo e browser, come nelle release precedenti;
//   - desktop (-desktop): avviato dall'app desktop Tauri, senza finestre; espone un'API di controllo locale
//     protetta da token (stato dei servizi, log, riavvio, arresto) e si chiude se l'app desktop termina.
package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"time"
)

var version = "dev"

type Settings struct {
	Paths    map[string]string `json:"paths"`
	Offline  bool              `json:"offline"`
	Services struct {
		OllamaURL string `json:"ollama_url"`
		// archivio modelli Ollama gia presente sul PC (scritto da INSTALLA): stessi modelli, niente doppioni
		OllamaModelsDir string `json:"ollama_models_dir"`
		ComfyURL        string `json:"comfyui_url"`
		AppHost         string `json:"app_host"`
		AppPort         int    `json:"app_port"`
	} `json:"services"`
}

type LockEntry struct {
	Version    string   `json:"version"`
	Path       string   `json:"path"`
	Exe        string   `json:"exe"`
	Python     string   `json:"python"`
	LaunchArgs []string `json:"launch_args"`
	Backend    string   `json:"backend"`
}

type Lock struct {
	Release    string               `json:"release"`
	Profiles   []string             `json:"profiles"`
	Components map[string]LockEntry `json:"components"`
}

// Stati di un servizio (l'interfaccia li traduce).
const (
	stPending   = "pending"   // non ancora avviato
	stStarting  = "starting"  // processo avviato, in attesa del controllo di salute
	stReady     = "ready"     // risponde (o avviato, se non ha un controllo di salute)
	stUnhealthy = "unhealthy" // processo vivo ma non risponde
	stCrashed   = "crashed"   // terminato inaspettatamente, riavvio in corso
	stGaveUp    = "gave_up"   // caduto troppe volte: non viene piu riavviato
	stStopped   = "stopped"   // arrestato
	stExternal  = "external"  // gia attivo al nostro avvio: non lo gestiamo
	stMissing   = "missing"   // non installato
	stFailed    = "failed"    // avvio non riuscito
)

type Service struct {
	Name      string
	Cmd       []string
	Dir       string
	Env       []string
	HealthURL string
	Optional  bool
	External  bool // gia in esecuzione al nostro avvio: non lo gestiamo

	mu        sync.Mutex
	proc      *exec.Cmd
	restarts  []time.Time
	stopped   bool
	state     string
	lastError string
	startedAt time.Time
	healthyAt time.Time
	alive     bool
	done      chan struct{}
}

var (
	home        string
	appRoot     string
	logsDir     string
	settings    Settings
	lock        Lock
	services    []*Service
	logger      *log.Logger
	stopOnce    sync.Once
	desktopMode bool
	exitFn      = os.Exit
	httpClient  = http.Client{Timeout: 2 * time.Second}
)

func lacsHome() string {
	if h := os.Getenv("LACS_HOME"); h != "" {
		return h
	}
	if runtime.GOOS == "windows" {
		base := os.Getenv("LOCALAPPDATA")
		if base == "" {
			base = filepath.Join(os.Getenv("USERPROFILE"), "AppData", "Local")
		}
		return filepath.Join(base, "LocalAICreativeStudio")
	}
	if x := os.Getenv("XDG_DATA_HOME"); x != "" {
		return filepath.Join(x, "local-ai-creative-studio")
	}
	h, _ := os.UserHomeDir()
	return filepath.Join(h, ".local", "share", "local-ai-creative-studio")
}

func dataPath(kind string) string {
	if p, ok := settings.Paths[kind]; ok && p != "" {
		return p
	}
	if kind == "database" {
		return filepath.Join(home, "data")
	}
	return filepath.Join(home, kind)
}

func loadJSON(path string, v any) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	b = []byte(strings.TrimPrefix(string(b), "\ufeff"))
	return json.Unmarshal(b, v)
}

func findAppRoot() string {
	if r := os.Getenv("LACS_APP_ROOT"); r != "" {
		return r
	}
	exe, err := os.Executable()
	if err == nil {
		dir := filepath.Dir(exe)
		for _, cand := range []string{filepath.Dir(dir), dir} {
			if _, err := os.Stat(filepath.Join(cand, "backend", "app", "main.py")); err == nil {
				return cand
			}
		}
	}
	var info struct {
		AppRoot string `json:"app_root"`
	}
	if loadJSON(filepath.Join(home, "install.json"), &info) == nil && info.AppRoot != "" {
		return info.AppRoot
	}
	wd, _ := os.Getwd()
	return wd
}

func venvPython(name string) string {
	if runtime.GOOS == "windows" {
		return filepath.Join(dataPath("tools"), "venvs", name, "Scripts", "python.exe")
	}
	return filepath.Join(dataPath("tools"), "venvs", name, "bin", "python")
}

func healthy(url string) bool {
	if url == "" {
		return false
	}
	r, err := httpClient.Get(url)
	if err != nil {
		return false
	}
	r.Body.Close()
	return r.StatusCode >= 200 && r.StatusCode < 300
}

func hostPort(url string) string {
	s := strings.TrimPrefix(strings.TrimPrefix(url, "http://"), "https://")
	return strings.TrimSuffix(s, "/")
}

func appURL() string {
	return fmt.Sprintf("http://%s:%d", settings.Services.AppHost, settings.Services.AppPort)
}

// comfyArgs toglie gli argomenti che ComfyUI non accetta piu (--directml, rimosso in ComfyUI 0.4x): con un argomento
// sconosciuto ComfyUI si chiude subito ("unrecognized arguments").
func comfyArgs(in []string) []string {
	out := make([]string, 0, len(in))
	for i := 0; i < len(in); i++ {
		if in[i] == "--directml" {
			if i+1 < len(in) && !strings.HasPrefix(in[i+1], "-") {
				i++ // indice del dispositivo
			}
			continue
		}
		if strings.HasPrefix(in[i], "--directml=") {
			continue
		}
		out = append(out, in[i])
	}
	return out
}

// comfyStale: ComfyUI installato con DirectML (fino alla 1.35), che ComfyUI 0.47 non supporta piu.
func comfyStale(e LockEntry) bool {
	if e.Backend == "directml" {
		return true
	}
	for _, a := range e.LaunchArgs {
		if a == "--directml" || strings.HasPrefix(a, "--directml=") {
			return true
		}
	}
	return false
}

func repairScript() string {
	p := filepath.Join(appRoot, "installer", "repair_comfyui.ps1")
	if _, err := os.Stat(p); err != nil {
		return ""
	}
	return p
}

func comfyService(e LockEntry) *Service {
	args := append([]string{e.Python, filepath.Join(e.Path, "main.py")}, comfyArgs(e.LaunchArgs)...)
	args = append(args, "--output-directory", filepath.Join(dataPath("cache"), "comfyui_output"))
	s := &Service{
		Name: "comfyui", Cmd: args, Dir: e.Path, Optional: true,
		Env:       []string{"TORCH_HOME=" + filepath.Join(dataPath("models"), "torch"), "PYTHONUTF8=1"},
		HealthURL: strings.TrimSuffix(settings.Services.ComfyURL, "/") + "/system_stats",
	}
	s.state = stPending
	if settings.Offline {
		s.Env = append(s.Env, "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "HF_DATASETS_OFFLINE=1",
			"HF_HUB_DISABLE_TELEMETRY=1", "DO_NOT_TRACK=1")
	}
	return s
}

var comfyRepairPending bool

func freshComfyEntry() (LockEntry, bool) {
	var fresh Lock
	if err := loadJSON(filepath.Join(dataPath("tools"), "components.lock.json"), &fresh); err != nil {
		return LockEntry{}, false
	}
	e, ok := fresh.Components["comfyui"]
	if !ok || e.Python == "" || comfyStale(e) {
		return LockEntry{}, false
	}
	return e, true
}

// addComfyFromLock: ComfyUI non era tra i servizi all'avvio (non installato o da riparare): lo aggiunge ora.
func addComfyFromLock() *Service {
	e, ok := freshComfyEntry()
	if !ok {
		return nil
	}
	s := comfyService(e)
	services = append(services, s)
	return s
}

// repairComfy: con il collegamento del desktop AVVIA.bat non viene eseguito, quindi e il launcher a riparare
// ComfyUI: apre una finestra con installer/repair_comfyui.ps1 e, quando ha finito, avvia ComfyUI.
func repairComfy() {
	if !comfyRepairPending {
		return
	}
	comfyRepairPending = false
	event("ComfyUI e installato con DirectML (non piu supportato): riparazione automatica in una finestra separata, poi ComfyUI parte da solo")
	say("  [!] ComfyUI va riparato: si apre una finestra separata (10-15 minuti la prima volta)")
	cmd := exec.Command("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", repairScript(), "-DaLauncher")
	cmd.Dir = appRoot
	cmd.Env = append(os.Environ(), "LACS_HOME="+home)
	newConsole(cmd)
	if err := cmd.Run(); err != nil {
		event("Riparazione di ComfyUI non riuscita (%v): vedi %s", err, filepath.Join(logsDir, "repair.log"))
		return
	}
	var fresh Lock
	if err := loadJSON(filepath.Join(dataPath("tools"), "components.lock.json"), &fresh); err != nil {
		event("components.lock.json non leggibile dopo la riparazione: %v", err)
		return
	}
	e, ok := fresh.Components["comfyui"]
	if !ok || e.Python == "" || comfyStale(e) {
		event("ComfyUI non risulta riparato: vedi %s", filepath.Join(logsDir, "repair.log"))
		return
	}
	s := comfyService(e)
	services = append(services, s)
	if err := s.start(); err != nil {
		event("%v", err)
		return
	}
	if waitHealthy(s, 240*time.Second) {
		event("ComfyUI riparato e pronto")
	} else {
		s.setState(stUnhealthy, "comfyui non risponde dopo la riparazione")
	}
}

func buildServices() {
	services = nil
	py := venvPython("app")
	if e, ok := lock.Components["app-venv"]; ok && e.Python != "" {
		py = e.Python
	}
	if e, ok := lock.Components["ollama"]; ok && e.Exe != "" {
		modelsDir := filepath.Join(dataPath("models"), "ollama")
		if d := settings.Services.OllamaModelsDir; d != "" {
			if st, err := os.Stat(d); err == nil && st.IsDir() {
				modelsDir = d
			}
		}
		services = append(services, &Service{
			Name: "ollama", Cmd: []string{e.Exe, "serve"}, Dir: filepath.Dir(e.Exe), Optional: true,
			Env:       []string{"OLLAMA_MODELS=" + modelsDir, "OLLAMA_HOST=" + hostPort(settings.Services.OllamaURL)},
			HealthURL: strings.TrimSuffix(settings.Services.OllamaURL, "/") + "/api/version",
		})
	}
	if e, ok := lock.Components["comfyui"]; ok && e.Python != "" {
		if comfyStale(e) && repairScript() != "" {
			// ComfyUI della 1.35 (DirectML): non puo partire; lo ripara repairComfy dopo l'avvio dello Studio
			comfyRepairPending = true
		} else {
			services = append(services, comfyService(e))
		}
	}
	// /api/system/health e leggero (non scansiona il database come /api/system/info)
	services = append(services, &Service{
		Name: "backend", Dir: appRoot, HealthURL: appURL() + "/api/system/health",
		Cmd: []string{py, "-m", "uvicorn", "backend.app.main:app", "--host", settings.Services.AppHost,
			"--port", fmt.Sprint(settings.Services.AppPort), "--log-level", "warning"},
		Env: []string{"PYTHONUTF8=1"},
	})
	services = append(services, &Service{
		Name: "worker", Dir: appRoot, Cmd: []string{py, "-m", "backend.app.worker"}, Env: []string{"PYTHONUTF8=1"},
	})
	for _, s := range services {
		s.state = stPending
		if settings.Offline {
			// modalita offline: le librerie di Hugging Face non provano a scaricare o aggiornare nulla
			s.Env = append(s.Env, "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "HF_DATASETS_OFFLINE=1",
				"HF_HUB_DISABLE_TELEMETRY=1", "DO_NOT_TRACK=1")
		}
	}
}

func serviceByName(name string) *Service {
	for _, s := range services {
		if s.Name == name {
			return s
		}
	}
	return nil
}

func (s *Service) setState(st, errMsg string) {
	s.mu.Lock()
	s.state = st
	if errMsg != "" {
		s.lastError = errMsg
	}
	s.mu.Unlock()
}

func (s *Service) start() error {
	started := false
	defer func() {
		if started {
			writePids() // dopo il rilascio di s.mu (le defer girano in ordine inverso)
		}
	}()
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.stopped {
		return nil
	}
	if _, err := os.Stat(s.Cmd[0]); err != nil {
		s.state = stMissing
		s.lastError = fmt.Sprintf("eseguibile non trovato (%s): eseguire INSTALLA.bat", s.Cmd[0])
		return fmt.Errorf("%s: %s", s.Name, s.lastError)
	}
	lf, err := os.OpenFile(filepath.Join(logsDir, s.Name+".log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	fmt.Fprintf(lf, "\n==== %s avvio %s ====\n", time.Now().Format(time.RFC3339), s.Name)
	cmd := exec.Command(s.Cmd[0], s.Cmd[1:]...)
	cmd.Dir = s.Dir
	cmd.Env = append(os.Environ(), s.Env...)
	cmd.Env = append(cmd.Env, "LACS_HOME="+home)
	if desktopMode {
		cmd.Env = append(cmd.Env, "LACS_DESKTOP=1") // il collaudo P12 verifica l'avvio dall'app desktop
	}
	cmd.Stdout, cmd.Stderr = lf, lf
	hideWindow(cmd)
	if err := cmd.Start(); err != nil {
		lf.Close()
		s.state = stFailed
		s.lastError = err.Error()
		return fmt.Errorf("%s: avvio non riuscito: %w", s.Name, err)
	}
	attachToJob(cmd)
	s.proc = cmd
	s.alive = true
	done := make(chan struct{})
	s.done = done
	s.startedAt = time.Now()
	if s.HealthURL == "" {
		s.state = stReady
	} else {
		s.state = stStarting
	}
	event("%s avviato (pid %d)", s.Name, cmd.Process.Pid)
	go func(c *exec.Cmd, f io.Closer) {
		err := c.Wait()
		f.Close()
		s.mu.Lock()
		if s.proc == c {
			s.alive = false
		}
		s.mu.Unlock()
		close(done)
		s.mu.Lock()
		stopped := s.stopped
		current := s.proc == c
		s.mu.Unlock()
		if stopped || !current {
			return
		}
		req := filepath.Join(logsDir, "shutdown.request")
		if _, e := os.Stat(req); e == nil && s.Name == "backend" {
			_ = os.Remove(req)
			event("%s: arresto richiesto dall'applicazione", s.Name)
			shutdown()
			exitFn(0)
			return
		}
		s.setState(stCrashed, fmt.Sprintf("terminato inaspettatamente: %v", err))
		event("%s terminato inaspettatamente: %v", s.Name, err)
		s.restartWithBackoff()
	}(cmd, lf)
	started = true
	return nil
}

func (s *Service) restartWithBackoff() {
	s.mu.Lock()
	now := time.Now()
	recent := s.restarts[:0]
	for _, t := range s.restarts {
		if now.Sub(t) < 10*time.Minute {
			recent = append(recent, t)
		}
	}
	s.restarts = append(recent, now)
	n := len(s.restarts)
	s.mu.Unlock()
	if n > 5 {
		msg := fmt.Sprintf("%s caduto %d volte in 10 minuti: non viene piu riavviato. Vedi %s", s.Name, n, filepath.Join(logsDir, s.Name+".log"))
		s.setState(stGaveUp, msg)
		event("%s", msg)
		say("  [!] " + msg)
		return
	}
	wait := time.Duration(n*n) * time.Second
	say(fmt.Sprintf("  [!] %s si e fermato: riavvio tra %s", s.Name, wait))
	time.Sleep(wait)
	if err := s.start(); err != nil {
		event("%v", err)
	}
}

// restart: riavvio manuale richiesto dall'utente (azzera il conteggio delle cadute).
func (s *Service) restart() error {
	s.mu.Lock()
	s.stopped = true
	p := s.proc
	done := s.done
	s.proc = nil
	s.alive = false
	s.restarts = nil
	s.External = false
	s.mu.Unlock()
	if p != nil && p.Process != nil {
		killTree(p.Process.Pid)
		waitDone(done, 10*time.Second)
	}
	s.mu.Lock()
	s.stopped = false
	s.lastError = ""
	s.mu.Unlock()
	if s.Name == "comfyui" {
		// dopo una riparazione PyTorch e gli argomenti di avvio possono essere cambiati: si rilegge il lock
		if e, ok := freshComfyEntry(); ok {
			ns := comfyService(e)
			s.mu.Lock()
			s.Cmd, s.Dir, s.Env = ns.Cmd, ns.Dir, ns.Env
			s.mu.Unlock()
		}
	}
	event("%s: riavvio richiesto", s.Name)
	return s.start()
}

func waitDone(done chan struct{}, d time.Duration) {
	if done == nil {
		return
	}
	select {
	case <-done:
	case <-time.After(d):
	}
}

func (s *Service) stop() {
	s.mu.Lock()
	s.stopped = true
	p := s.proc
	s.state = stStopped
	s.mu.Unlock()
	if p != nil && p.Process != nil {
		killTree(p.Process.Pid)
	}
}

func writePids() {
	var b strings.Builder
	for _, s := range services {
		s.mu.Lock()
		if s.proc != nil && s.proc.Process != nil {
			fmt.Fprintf(&b, "%d\n", s.proc.Process.Pid)
		}
		s.mu.Unlock()
	}
	_ = os.WriteFile(filepath.Join(logsDir, "launcher.pids"), []byte(b.String()), 0o644)
}

func waitHealthy(s *Service, timeout time.Duration) bool {
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if healthy(s.HealthURL) {
			s.mu.Lock()
			s.state = stReady
			s.healthyAt = time.Now()
			s.mu.Unlock()
			return true
		}
		s.mu.Lock()
		st := s.state
		s.mu.Unlock()
		if st == stMissing || st == stFailed || st == stGaveUp {
			return false
		}
		time.Sleep(500 * time.Millisecond)
	}
	return false
}

// shutdown: chiusura ordinata. Il backend chiude la sessione (nessun falso allarme di crash al prossimo avvio),
// poi i processi vengono arrestati in ordine inverso.
func shutdown() {
	stopOnce.Do(func() {
		say("\n  Arresto dello Studio in corso...")
		setOverall("stopping")
		if b := serviceByName("backend"); b != nil && !b.External {
			b.mu.Lock()
			p, done := b.proc, b.done
			b.stopped = true
			b.mu.Unlock()
			if p != nil {
				c := http.Client{Timeout: 3 * time.Second}
				if r, err := c.Post(appURL()+"/api/system/shutdown", "application/json", nil); err == nil {
					r.Body.Close()
					waitDone(done, 5*time.Second)
				}
			}
		}
		type pending struct {
			pid  int
			done chan struct{}
		}
		var waits []pending
		for i := len(services) - 1; i >= 0; i-- {
			s := services[i]
			if s.External {
				continue
			}
			s.mu.Lock()
			if s.proc != nil && s.proc.Process != nil && s.alive {
				waits = append(waits, pending{s.proc.Process.Pid, s.done})
			}
			s.mu.Unlock()
			s.stop()
		}
		// chi non si chiude entro 8 secondi viene terminato d'autorita
		deadline := time.Now().Add(8 * time.Second)
		for _, w := range waits {
			waitDone(w.done, time.Until(deadline))
			if processAlive(w.pid) {
				forceKill(w.pid)
				event("processo %d terminato forzatamente durante l'arresto", w.pid)
			}
		}
		_ = os.Remove(filepath.Join(logsDir, "launcher.pids"))
		_ = os.Remove(filepath.Join(logsDir, "shutdown.request"))
		setOverall("stopped")
		event("Launcher arrestato")
	})
}

func check() int {
	fmt.Printf("Local AI Creative Studio launcher %s\nApp: %s\nDati: %s\n", version, appRoot, home)
	fmt.Printf("Profili installati: %v (release %s)\n", lock.Profiles, lock.Release)
	bad := 0
	for _, s := range services {
		state := "non attivo"
		if s.HealthURL == "" {
			state = "nessun controllo (worker)"
		} else if healthy(s.HealthURL) {
			state = "ATTIVO"
		}
		_, err := os.Stat(s.Cmd[0])
		inst := "installato"
		if err != nil {
			inst = "NON INSTALLATO"
			if !s.Optional {
				bad++
			}
		}
		fmt.Printf("  %-8s %-15s %s\n", s.Name, inst, state)
	}
	return bad
}

func openBrowser(url string) {
	var cmd *exec.Cmd
	switch runtime.GOOS {
	case "windows":
		cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", url)
	case "darwin":
		cmd = exec.Command("open", url)
	default:
		cmd = exec.Command("xdg-open", url)
	}
	_ = cmd.Start()
}

// say scrive sulla console (solo nel modo console).
func say(msg string) {
	if !desktopMode {
		fmt.Println(msg)
	}
}

func setup() {
	home = lacsHome()
	settings.Services.OllamaURL = "http://127.0.0.1:11434"
	settings.Services.ComfyURL = "http://127.0.0.1:8188"
	settings.Services.AppHost = "127.0.0.1"
	settings.Services.AppPort = 8080
	_ = loadJSON(filepath.Join(home, "settings.json"), &settings)
	if settings.Services.AppPort == 0 {
		settings.Services.AppPort = 8080
	}
	if settings.Services.AppHost == "" {
		settings.Services.AppHost = "127.0.0.1"
	}
	logsDir = dataPath("logs")
	_ = os.MkdirAll(logsDir, 0o755)
	lf, _ := os.OpenFile(filepath.Join(logsDir, "launcher.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	logger = log.New(io.MultiWriter(lf), "", log.LstdFlags)
	appRoot = findAppRoot()
	if b, err := os.ReadFile(filepath.Join(appRoot, "VERSION")); err == nil {
		version = strings.TrimSpace(string(b))
	}
	if err := loadJSON(filepath.Join(dataPath("tools"), "components.lock.json"), &lock); err != nil && !errors.Is(err, os.ErrNotExist) {
		logger.Printf("components.lock.json non leggibile: %v", err)
	}
	buildServices()
}

// startAll avvia i servizi in ordine; restituisce un errore se un servizio obbligatorio non parte.
func startAll() error {
	for _, s := range services {
		if s.HealthURL != "" && healthy(s.HealthURL) {
			s.External = true
			s.setState(stExternal, "")
			say(fmt.Sprintf("  [OK] %s gia attivo: uso l'istanza esistente", s.Name))
			event("%s gia attivo: uso l'istanza esistente", s.Name)
			continue
		}
		if err := s.start(); err != nil {
			if s.Optional {
				say(fmt.Sprintf("  [!] %v", err))
				event("%v", err)
				continue
			}
			say(fmt.Sprintf("  [ERRORE] %v", err))
			event("%v", err)
			return err
		}
		if s.HealthURL == "" {
			say(fmt.Sprintf("  [OK] %s avviato", s.Name))
			continue
		}
		limit := 60 * time.Second
		if s.Name == "comfyui" {
			limit = 240 * time.Second
		}
		if waitHealthy(s, limit) {
			say(fmt.Sprintf("  [OK] %s pronto", s.Name))
			continue
		}
		msg := fmt.Sprintf("%s non risponde dopo %s (log: %s)", s.Name, limit, filepath.Join(logsDir, s.Name+".log"))
		s.setState(stUnhealthy, msg)
		say("  [!] " + msg)
		event("%s", msg)
		if !s.Optional {
			return errors.New(msg)
		}
	}
	return nil
}

// monitor: controllo di salute continuo; nel modo console chiude tutto se il backend sparisce.
func monitor() {
	backend := serviceByName("backend")
	misses := 0
	for {
		time.Sleep(2 * time.Second)
		if overall() == "stopping" || overall() == "stopped" {
			return
		}
		for _, s := range services {
			if s.HealthURL == "" {
				continue
			}
			s.mu.Lock()
			st := s.state
			s.mu.Unlock()
			if st != stReady && st != stUnhealthy && st != stExternal && st != stStarting {
				continue
			}
			if healthy(s.HealthURL) {
				s.mu.Lock()
				if s.state == stUnhealthy || s.state == stStarting {
					s.state = stReady // anche dopo un riavvio automatico
				}
				s.healthyAt = time.Now()
				s.mu.Unlock()
			} else if st == stReady {
				s.setState(stUnhealthy, "non risponde al controllo di salute")
			} else if st == stStarting && time.Since(startedOf(s)) > 4*time.Minute {
				s.setState(stUnhealthy, "non risponde dopo il riavvio")
			}
		}
		if backend == nil || healthy(backend.HealthURL) {
			misses = 0
			continue
		}
		misses++
		backend.mu.Lock()
		gaveUp := len(backend.restarts) > 5
		backend.mu.Unlock()
		if !desktopMode && (gaveUp || misses > 60) {
			say("  Backend non piu disponibile: arresto.")
			shutdown()
			return
		}
	}
}

func main() {
	checkOnly := flag.Bool("check", false, "mostra lo stato dei componenti ed esce")
	noBrowser := flag.Bool("no-browser", false, "non aprire il browser")
	stopOnly := flag.Bool("stop", false, "arresta uno Studio in esecuzione")
	desktop := flag.Bool("desktop", false, "modo app desktop: nessuna finestra, API di controllo locale")
	controlAddr := flag.String("control-addr", "127.0.0.1:0", "indirizzo dell'API di controllo (modo desktop)")
	parentPID := flag.Int("parent-pid", 0, "termina se questo processo (l'app desktop) si chiude")
	flag.Parse()
	desktopMode = *desktop

	setup()

	if *checkOnly {
		os.Exit(check())
	}
	if *stopOnly {
		stopRunning()
		fmt.Println("Studio arrestato")
		return
	}
	if desktopMode {
		runDesktop(*controlAddr, *parentPID)
		return
	}

	fmt.Printf("\n  LOCAL AI CREATIVE STUDIO %s\n  Chiudi questa finestra (o premi Ctrl+C) per arrestare lo Studio.\n\n", version)
	event("Launcher %s avviato. App=%s Home=%s", version, appRoot, home)
	if healthy(appURL() + "/api/system/health") {
		fmt.Println("  Lo Studio e gia in esecuzione: apro il browser.")
		openBrowser(appURL())
		return
	}
	go syncInstall()
	recoverOrphans()
	initJob()
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	go func() { <-sig; shutdown(); os.Exit(0) }()

	if err := startAll(); err != nil {
		shutdown()
		fmt.Println("  Premi Invio per chiudere.")
		fmt.Scanln()
		os.Exit(1)
	}
	setOverall("ready")
	go repairComfy()
	fmt.Printf("\n  Studio pronto su %s\n", appURL())
	if !*noBrowser {
		openBrowser(appURL())
	}
	// il backend puo chiedere lo spegnimento (/api/system/shutdown): il launcher se ne accorge e chiude tutto
	monitor()
}

func stopRunning() {
	// istanza desktop: chiusura ordinata tramite l'API di controllo
	var info supervisorInfo
	if loadJSON(filepath.Join(logsDir, "supervisor.json"), &info) == nil && info.ControlURL != "" {
		req, _ := http.NewRequest("POST", info.ControlURL+"/v1/shutdown", nil)
		req.Header.Set("X-LACS-Token", info.Token)
		if r, err := httpClient.Do(req); err == nil {
			r.Body.Close()
			time.Sleep(2 * time.Second)
		}
	}
	if r, err := httpClient.Post(appURL()+"/api/system/shutdown", "application/json", nil); err == nil {
		r.Body.Close()
	}
	if b, err := os.ReadFile(filepath.Join(logsDir, "launcher.pids")); err == nil {
		for _, l := range strings.Fields(string(b)) {
			var pid int
			fmt.Sscan(l, &pid)
			if pid > 0 {
				killTree(pid)
			}
		}
	}
}

func startedOf(s *Service) time.Time {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.startedAt
}
