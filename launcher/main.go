// StudioLauncher: Process Supervisor di Local AI Creative Studio (sez. 24, P10).
//
// Avvia e sorveglia Ollama, ComfyUI, backend FastAPI e worker; controlla lo stato di salute,
// riavvia i processi caduti con backoff, scrive i log, apre il browser e alla chiusura arresta
// tutti i processi figli (anche in caso di chiusura della finestra).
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
	Services struct {
		OllamaURL string `json:"ollama_url"`
		ComfyURL  string `json:"comfyui_url"`
		AppHost   string `json:"app_host"`
		AppPort   int    `json:"app_port"`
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

type Service struct {
	Name      string
	Cmd       []string
	Dir       string
	Env       []string
	HealthURL string
	Optional  bool
	External  bool // gia in esecuzione al nostro avvio: non lo gestiamo

	mu       sync.Mutex
	proc     *exec.Cmd
	restarts []time.Time
	stopped  bool
}

var (
	home     string
	appRoot  string
	logsDir  string
	settings Settings
	lock     Lock
	services []*Service
	logger   *log.Logger
	stopOnce sync.Once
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
	c := http.Client{Timeout: 2 * time.Second}
	r, err := c.Get(url)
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

func buildServices() {
	appURL := fmt.Sprintf("http://%s:%d", settings.Services.AppHost, settings.Services.AppPort)
	py := venvPython("app")
	if e, ok := lock.Components["app-venv"]; ok && e.Python != "" {
		py = e.Python
	}
	if e, ok := lock.Components["ollama"]; ok && e.Exe != "" {
		services = append(services, &Service{
			Name: "ollama", Cmd: []string{e.Exe, "serve"}, Dir: filepath.Dir(e.Exe), Optional: true,
			Env:       []string{"OLLAMA_MODELS=" + filepath.Join(dataPath("models"), "ollama"), "OLLAMA_HOST=" + hostPort(settings.Services.OllamaURL)},
			HealthURL: strings.TrimSuffix(settings.Services.OllamaURL, "/") + "/api/version",
		})
	}
	if e, ok := lock.Components["comfyui"]; ok && e.Python != "" {
		args := append([]string{e.Python, filepath.Join(e.Path, "main.py")}, e.LaunchArgs...)
		args = append(args, "--output-directory", filepath.Join(dataPath("cache"), "comfyui_output"))
		services = append(services, &Service{
			Name: "comfyui", Cmd: args, Dir: e.Path, Optional: true,
			Env:       []string{"TORCH_HOME=" + filepath.Join(dataPath("models"), "torch"), "PYTHONUTF8=1"},
			HealthURL: strings.TrimSuffix(settings.Services.ComfyURL, "/") + "/system_stats",
		})
	}
	services = append(services, &Service{
		Name: "backend", Dir: appRoot, HealthURL: appURL + "/api/system/info",
		Cmd: []string{py, "-m", "uvicorn", "backend.app.main:app", "--host", settings.Services.AppHost,
			"--port", fmt.Sprint(settings.Services.AppPort), "--log-level", "warning"},
		Env: []string{"PYTHONUTF8=1"},
	})
	services = append(services, &Service{
		Name: "worker", Dir: appRoot, Cmd: []string{py, "-m", "backend.app.worker"}, Env: []string{"PYTHONUTF8=1"},
	})
}

func (s *Service) start() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.stopped {
		return nil
	}
	if _, err := os.Stat(s.Cmd[0]); err != nil {
		return fmt.Errorf("%s: eseguibile non trovato (%s): eseguire INSTALLA.bat", s.Name, s.Cmd[0])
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
	cmd.Stdout, cmd.Stderr = lf, lf
	hideWindow(cmd)
	if err := cmd.Start(); err != nil {
		lf.Close()
		return fmt.Errorf("%s: avvio non riuscito: %w", s.Name, err)
	}
	attachToJob(cmd)
	s.proc = cmd
	logger.Printf("%s avviato (pid %d)", s.Name, cmd.Process.Pid)
	go func(c *exec.Cmd, f io.Closer) {
		err := c.Wait()
		f.Close()
		s.mu.Lock()
		stopped := s.stopped
		s.mu.Unlock()
		if stopped {
			return
		}
		req := filepath.Join(logsDir, "shutdown.request")
		if _, e := os.Stat(req); e == nil {
			_ = os.Remove(req)
			logger.Printf("%s: arresto richiesto dall'applicazione", s.Name)
			shutdown()
			os.Exit(0)
		}
		logger.Printf("%s terminato inaspettatamente: %v", s.Name, err)
		s.restartWithBackoff()
	}(cmd, lf)
	go writePids() // eseguito dopo il rilascio di s.mu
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
		logger.Print(msg)
		fmt.Println("  [!] " + msg)
		return
	}
	wait := time.Duration(n*n) * time.Second
	fmt.Printf("  [!] %s si e fermato: riavvio tra %s\n", s.Name, wait)
	time.Sleep(wait)
	if err := s.start(); err != nil {
		logger.Print(err)
	}
}

func (s *Service) stop() {
	s.mu.Lock()
	s.stopped = true
	p := s.proc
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
			return true
		}
		time.Sleep(time.Second)
	}
	return false
}

func shutdown() {
	stopOnce.Do(func() {
		fmt.Println("\n  Arresto dello Studio in corso...")
		for i := len(services) - 1; i >= 0; i-- {
			if !services[i].External {
				services[i].stop()
			}
		}
		_ = os.Remove(filepath.Join(logsDir, "launcher.pids"))
		logger.Print("Launcher arrestato")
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

func main() {
	checkOnly := flag.Bool("check", false, "mostra lo stato dei componenti ed esce")
	noBrowser := flag.Bool("no-browser", false, "non aprire il browser")
	stopOnly := flag.Bool("stop", false, "arresta uno Studio in esecuzione")
	flag.Parse()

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

	if *checkOnly {
		os.Exit(check())
	}
	appURL := fmt.Sprintf("http://%s:%d", settings.Services.AppHost, settings.Services.AppPort)
	if *stopOnly {
		http.Post(appURL+"/api/system/shutdown", "application/json", nil)
		if b, err := os.ReadFile(filepath.Join(logsDir, "launcher.pids")); err == nil {
			for _, l := range strings.Fields(string(b)) {
				var pid int
				fmt.Sscan(l, &pid)
				if pid > 0 {
					killTree(pid)
				}
			}
		}
		fmt.Println("Studio arrestato")
		return
	}

	fmt.Printf("\n  LOCAL AI CREATIVE STUDIO %s\n  Chiudi questa finestra (o premi Ctrl+C) per arrestare lo Studio.\n\n", version)
	logger.Printf("Launcher %s avviato. App=%s Home=%s", version, appRoot, home)
	if healthy(appURL + "/api/system/info") {
		fmt.Println("  Lo Studio e gia in esecuzione: apro il browser.")
		openBrowser(appURL)
		return
	}
	initJob()
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	go func() { <-sig; shutdown(); os.Exit(0) }()

	for _, s := range services {
		if s.HealthURL != "" && healthy(s.HealthURL) {
			s.External = true
			fmt.Printf("  [OK] %s gia attivo: uso l'istanza esistente\n", s.Name)
			continue
		}
		if err := s.start(); err != nil {
			if s.Optional {
				fmt.Printf("  [!] %v\n", err)
				continue
			}
			fmt.Printf("  [ERRORE] %v\n", err)
			logger.Print(err)
			shutdown()
			fmt.Println("  Premi Invio per chiudere.")
			fmt.Scanln()
			os.Exit(1)
		}
		if s.HealthURL != "" {
			limit := 60 * time.Second
			if s.Name == "comfyui" {
				limit = 240 * time.Second
			}
			if waitHealthy(s, limit) {
				fmt.Printf("  [OK] %s pronto\n", s.Name)
			} else {
				fmt.Printf("  [!] %s non risponde dopo %s (log: %s)\n", s.Name, limit, filepath.Join(logsDir, s.Name+".log"))
				if !s.Optional {
					shutdown()
					fmt.Println("  Premi Invio per chiudere.")
					fmt.Scanln()
					os.Exit(1)
				}
			}
		} else {
			fmt.Printf("  [OK] %s avviato\n", s.Name)
		}
	}
	fmt.Printf("\n  Studio pronto su %s\n", appURL)
	if !*noBrowser {
		openBrowser(appURL)
	}
	// il backend puo chiedere lo spegnimento (/api/system/shutdown): il launcher se ne accorge e chiude tutto
	backend := services[len(services)-2]
	misses := 0
	for {
		time.Sleep(5 * time.Second)
		if healthy(backend.HealthURL) {
			misses = 0
			continue
		}
		misses++
		backend.mu.Lock()
		gaveUp := len(backend.restarts) > 5
		backend.mu.Unlock()
		if gaveUp || misses > 24 {
			fmt.Println("  Backend non piu disponibile: arresto.")
			shutdown()
			return
		}
	}
}
