package main

// Modo desktop: API di controllo locale per l'app desktop, eventi, recovery dei processi orfani,
// sorveglianza del processo padre.

import (
	"bufio"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

type supervisorInfo struct {
	ControlURL string `json:"control_url"`
	Token      string `json:"token"`
	PID        int    `json:"pid"`
	Version    string `json:"version"`
	StartedAt  string `json:"started_at"`
}

type eventItem struct {
	At  string `json:"at"`
	Msg string `json:"msg"`
}

var (
	evMu       sync.Mutex
	events     []eventItem
	ovMu       sync.Mutex
	ovState    = "starting"
	ovError    string
	startedAt  = time.Now()
	recoveryMu sync.Mutex
	recovery   = map[string]any{"unclean_previous": false, "orphans_stopped": 0}
)

// event registra un messaggio nel log del launcher e negli ultimi eventi mostrati dall'app.
func event(format string, a ...any) {
	msg := fmt.Sprintf(format, a...)
	if logger != nil {
		logger.Print(msg)
	}
	evMu.Lock()
	events = append(events, eventItem{time.Now().Format(time.RFC3339), msg})
	if len(events) > 200 {
		events = events[len(events)-200:]
	}
	evMu.Unlock()
}

func setOverall(s string) {
	ovMu.Lock()
	ovState = s
	ovMu.Unlock()
}

func overall() string {
	ovMu.Lock()
	defer ovMu.Unlock()
	return ovState
}

// recoverOrphans: se il launcher precedente non si e chiuso bene restano i suoi processi (backend, worker,
// ComfyUI...). Vengono arrestati solo quelli che appartengono allo Studio (eseguibile nelle sue cartelle).
func recoverOrphans() int {
	f := filepath.Join(logsDir, "launcher.pids")
	b, err := os.ReadFile(f)
	if err != nil {
		return 0
	}
	recoveryMu.Lock()
	recovery["unclean_previous"] = true
	recoveryMu.Unlock()
	roots := []string{dataPath("tools"), appRoot}
	for _, e := range lock.Components {
		for _, p := range []string{e.Exe, e.Python, e.Path} {
			if p != "" {
				roots = append(roots, p)
			}
		}
	}
	n := 0
	var killed []int
	for _, l := range strings.Fields(string(b)) {
		pid, _ := strconv.Atoi(l)
		if pid <= 0 || pid == os.Getpid() || !processAlive(pid) {
			continue
		}
		img := processImage(pid)
		if !ownedBy(img, roots) && !ownedCommand(processCommand(pid), roots) {
			event("processo %d della sessione precedente non riconosciuto (%s): lasciato com'e", pid, img)
			continue
		}
		killTree(pid)
		killed = append(killed, pid)
		n++
		event("arrestato il processo orfano %d della sessione precedente (%s)", pid, img)
	}
	// si aspetta che gli orfani siano davvero terminati (porte libere) prima di avviare i nuovi servizi
	deadline := time.Now().Add(10 * time.Second)
	for _, pid := range killed {
		for processAlive(pid) && time.Now().Before(deadline) {
			time.Sleep(100 * time.Millisecond)
		}
		if processAlive(pid) {
			forceKill(pid)
		}
	}
	_ = os.Remove(f)
	recoveryMu.Lock()
	recovery["orphans_stopped"] = n
	recoveryMu.Unlock()
	event("la sessione precedente non si era chiusa correttamente: %d processi orfani arrestati", n)
	return n
}

// ownedCommand: riconosce dal comando i processi Python dello Studio (backend, worker, ComfyUI del venv).
func ownedCommand(cmd string, roots []string) bool {
	if cmd == "" {
		return false
	}
	if strings.Contains(cmd, "backend.app.main:app") || strings.Contains(cmd, "backend.app.worker") {
		return true
	}
	for _, f := range strings.Fields(cmd) {
		if ownedBy(f, roots) && f != "" {
			return true
		}
	}
	return false
}

func ownedBy(img string, roots []string) bool {
	if img == "" {
		return false
	}
	clean := func(p string) string { return strings.ToLower(filepath.Clean(p)) }
	ci := clean(img)
	for _, r := range roots {
		cr := clean(r)
		if cr == "." || cr == "" {
			continue
		}
		if ci == cr || strings.HasPrefix(ci, cr+string(filepath.Separator)) {
			return true
		}
	}
	return false
}

func randomToken() string {
	b := make([]byte, 24)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

type serviceStatus struct {
	Name      string `json:"name"`
	State     string `json:"state"`
	Optional  bool   `json:"optional"`
	Managed   bool   `json:"managed"`
	PID       int    `json:"pid,omitempty"`
	Restarts  int    `json:"restarts"`
	LastError string `json:"last_error,omitempty"`
	StartedAt string `json:"started_at,omitempty"`
	HealthyAt string `json:"healthy_at,omitempty"`
	HealthURL string `json:"health_url,omitempty"`
	Log       string `json:"log"`
}

func ts(t time.Time) string {
	if t.IsZero() {
		return ""
	}
	return t.Format(time.RFC3339)
}

func statusPayload() map[string]any {
	var list []serviceStatus
	degraded := false
	for _, s := range services {
		s.mu.Lock()
		st := serviceStatus{
			Name: s.Name, State: s.state, Optional: s.Optional, Managed: !s.External, Restarts: len(s.restarts),
			LastError: s.lastError, StartedAt: ts(s.startedAt), HealthyAt: ts(s.healthyAt), HealthURL: s.HealthURL,
			Log: filepath.Join(logsDir, s.Name+".log"),
		}
		if s.proc != nil && s.proc.Process != nil && s.alive {
			st.PID = s.proc.Process.Pid
		}
		s.mu.Unlock()
		if !st.Optional && st.State != stReady && st.State != stExternal {
			degraded = true
		}
		list = append(list, st)
	}
	state := overall()
	if state == "ready" && degraded {
		state = "degraded"
	}
	evMu.Lock()
	ev := append([]eventItem(nil), events...)
	evMu.Unlock()
	if len(ev) > 50 {
		ev = ev[len(ev)-50:]
	}
	recoveryMu.Lock()
	rec := map[string]any{}
	for k, v := range recovery {
		rec[k] = v
	}
	recoveryMu.Unlock()
	ovMu.Lock()
	errMsg := ovError
	ovMu.Unlock()
	return map[string]any{
		"version": version, "state": state, "error": errMsg, "app_url": appURL(), "started_at": ts(startedAt),
		"home": home, "app_root": appRoot, "logs_dir": logsDir, "pid": os.Getpid(), "services": list,
		"events": ev, "recovery": rec, "release": lock.Release, "profiles": lock.Profiles,
	}
}

func tailFile(path string, n int) []string {
	f, err := os.Open(path)
	if err != nil {
		return []string{}
	}
	defer f.Close()
	st, _ := f.Stat()
	const maxRead = 1 << 20
	if st != nil && st.Size() > maxRead {
		_, _ = f.Seek(st.Size()-maxRead, 0)
	}
	var lines []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64*1024), 1<<20)
	for sc.Scan() {
		lines = append(lines, sc.Text())
		if len(lines) > 4*n {
			lines = lines[len(lines)-n:]
		}
	}
	if len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return lines
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

// controlHandler: API di controllo. Solo da 127.0.0.1, con token e Host locale (niente DNS rebinding).
func controlHandler(token string) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/status", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, statusPayload())
	})
	mux.HandleFunc("GET /v1/logs/{name}", func(w http.ResponseWriter, r *http.Request) {
		name := r.PathValue("name")
		if name != "launcher" && serviceByName(name) == nil {
			writeJSON(w, 404, map[string]string{"error": "servizio sconosciuto"})
			return
		}
		n, _ := strconv.Atoi(r.URL.Query().Get("tail"))
		if n <= 0 || n > 2000 {
			n = 200
		}
		path := filepath.Join(logsDir, name+".log")
		writeJSON(w, 200, map[string]any{"name": name, "path": path, "lines": tailFile(path, n)})
	})
	mux.HandleFunc("POST /v1/services/{name}/stop", func(w http.ResponseWriter, r *http.Request) {
		s := serviceByName(r.PathValue("name"))
		if s == nil {
			writeJSON(w, 404, map[string]string{"error": "servizio sconosciuto"})
			return
		}
		s.mu.Lock()
		done := s.done
		s.mu.Unlock()
		s.stop()
		waitDone(done, 15*time.Second)
		event("%s: arrestato su richiesta", s.Name)
		writeJSON(w, 200, map[string]any{"ok": true, "service": s.Name})
	})
	mux.HandleFunc("POST /v1/services/{name}/restart", func(w http.ResponseWriter, r *http.Request) {
		s := serviceByName(r.PathValue("name"))
		if s == nil && r.PathValue("name") == "comfyui" {
			s = addComfyFromLock() // installato o riparato dopo l'avvio dello Studio
		}
		if s == nil {
			writeJSON(w, 404, map[string]string{"error": "servizio sconosciuto"})
			return
		}
		go func() {
			if err := s.restart(); err != nil {
				event("%v", err)
				return
			}
			if s.HealthURL != "" {
				limit := 90 * time.Second
				if s.Name == "comfyui" {
					limit = 240 * time.Second
				}
				if !waitHealthy(s, limit) {
					s.setState(stUnhealthy, "non risponde dopo il riavvio")
				}
			}
			refreshOverall()
		}()
		writeJSON(w, 202, map[string]any{"ok": true, "service": s.Name})
	})
	mux.HandleFunc("POST /v1/retry", func(w http.ResponseWriter, r *http.Request) {
		go retryFailed()
		writeJSON(w, 202, map[string]any{"ok": true})
	})
	mux.HandleFunc("POST /v1/shutdown", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 202, map[string]any{"ok": true})
		go func() {
			time.Sleep(100 * time.Millisecond)
			shutdown()
			exitFn(0)
		}()
	})
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		host, _, _ := net.SplitHostPort(r.Host)
		if host != "127.0.0.1" && host != "localhost" {
			writeJSON(w, 403, map[string]string{"error": "host non consentito"})
			return
		}
		if subtle.ConstantTimeCompare([]byte(r.Header.Get("X-LACS-Token")), []byte(token)) != 1 {
			writeJSON(w, 401, map[string]string{"error": "token mancante o errato"})
			return
		}
		mux.ServeHTTP(w, r)
	})
}

// refreshOverall: dopo un riavvio manuale lo stato complessivo torna "ready" se i servizi obbligatori rispondono.
func refreshOverall() {
	st := overall()
	if st == "stopping" || st == "stopped" {
		return
	}
	for _, s := range services {
		s.mu.Lock()
		ok := s.Optional || s.state == stReady || s.state == stExternal
		s.mu.Unlock()
		if !ok {
			return
		}
	}
	ovMu.Lock()
	ovState, ovError = "ready", ""
	ovMu.Unlock()
}

// retryFailed: "Riprova" dall'app, riavvia i servizi che non sono pronti.
func retryFailed() {
	setOverall("starting")
	for _, s := range services {
		s.mu.Lock()
		st := s.state
		s.mu.Unlock()
		if st == stReady || st == stExternal {
			continue
		}
		if s.HealthURL != "" && healthy(s.HealthURL) {
			s.setState(stReady, "")
			continue
		}
		if err := s.restart(); err != nil {
			event("%v", err)
			continue
		}
		if s.HealthURL != "" && !waitHealthy(s, 90*time.Second) {
			s.setState(stUnhealthy, "non risponde")
		}
	}
	refreshOverall()
	if overall() == "starting" {
		ovMu.Lock()
		ovState, ovError = "failed", "alcuni servizi obbligatori non sono partiti"
		ovMu.Unlock()
	}
}

func watchParent(pid int) {
	for {
		time.Sleep(2 * time.Second)
		if !processAlive(pid) {
			event("l'app desktop (pid %d) non e piu attiva: arresto dei servizi", pid)
			shutdown()
			exitFn(0)
			return
		}
	}
}

func runDesktop(addr string, parentPID int) {
	event("Launcher %s avviato in modo desktop. App=%s Home=%s", version, appRoot, home)
	token := os.Getenv("LACS_CONTROL_TOKEN")
	if len(token) < 16 {
		token = randomToken()
	}
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		fmt.Printf("{\"event\":\"error\",\"error\":%q}\n", err.Error())
		os.Exit(2)
	}
	url := "http://" + ln.Addr().String()
	info := supervisorInfo{ControlURL: url, Token: token, PID: os.Getpid(), Version: version, StartedAt: ts(startedAt)}
	b, _ := json.Marshal(info)
	_ = os.WriteFile(filepath.Join(logsDir, "supervisor.json"), b, 0o600)
	// prima riga sullo stdout: l'app desktop la legge per sapere dove trovare l'API (il token lo conosce gia)
	fmt.Printf("{\"event\":\"control\",\"url\":%q,\"pid\":%d,\"version\":%q}\n", url, os.Getpid(), version)
	srv := &http.Server{Handler: controlHandler(token), ReadHeaderTimeout: 5 * time.Second}
	go func() { _ = srv.Serve(ln) }()

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	go func() { <-sig; shutdown(); exitFn(0) }()
	if parentPID > 0 {
		go watchParent(parentPID)
	}
	go syncInstall()
	recoverOrphans()
	initJob()
	if err := startAll(); err != nil {
		ovMu.Lock()
		ovState, ovError = "failed", err.Error()
		ovMu.Unlock()
	} else {
		setOverall("ready")
		event("Studio pronto su %s", appURL())
	}
	go repairComfy()
	monitor()
	// monitor esce solo durante l'arresto: si attende che shutdown termini il processo
	select {}
}
