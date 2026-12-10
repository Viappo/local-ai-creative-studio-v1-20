package main

import (
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func freePort(t *testing.T) int {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port
}

func python(t *testing.T) string {
	for _, p := range []string{"python3", "python"} {
		if x, err := exec.LookPath(p); err == nil {
			return x
		}
	}
	t.Skip("python non disponibile")
	return ""
}

// ambiente isolato: servizi finti (un server HTTP con controllo di salute e un worker senza)
func setupFake(t *testing.T) (*Service, *Service) {
	t.Helper()
	home = t.TempDir()
	appRoot = t.TempDir()
	logsDir = filepath.Join(home, "logs")
	_ = os.MkdirAll(logsDir, 0o755)
	logger = log.New(io.Discard, "", 0)
	settings.Services.AppHost = "127.0.0.1"
	settings.Services.AppPort = freePort(t)
	lock = Lock{Components: map[string]LockEntry{}}
	stopOnce = sync.Once{}
	setOverall("starting")
	desktopMode = true
	exitFn = func(int) {}
	py := python(t)
	port := freePort(t)
	web := &Service{Name: "web", Cmd: []string{py, "-m", "http.server", fmt.Sprint(port), "--bind", "127.0.0.1"},
		Dir: home, HealthURL: fmt.Sprintf("http://127.0.0.1:%d/", port), state: stPending}
	sleeper := "/bin/sleep"
	if _, err := os.Stat(sleeper); err != nil {
		t.Skip("sleep non disponibile")
	}
	worker := &Service{Name: "worker", Cmd: []string{sleeper, "300"}, Dir: home, state: stPending}
	services = []*Service{web, worker}
	t.Cleanup(func() {
		for _, s := range services {
			s.mu.Lock()
			done := s.done
			s.mu.Unlock()
			s.stop()
			waitDone(done, 5*time.Second)
		}
		time.Sleep(200 * time.Millisecond)
	})
	return web, worker
}

func get(t *testing.T, srv *httptest.Server, path, token string, v any) int {
	req, _ := http.NewRequest("GET", srv.URL+path, nil)
	if token != "" {
		req.Header.Set("X-LACS-Token", token)
	}
	r, err := srv.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer r.Body.Close()
	if v != nil {
		_ = json.NewDecoder(r.Body).Decode(v)
	}
	return r.StatusCode
}

func post(t *testing.T, srv *httptest.Server, path, token string) int {
	req, _ := http.NewRequest("POST", srv.URL+path, nil)
	req.Header.Set("X-LACS-Token", token)
	r, err := srv.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	r.Body.Close()
	return r.StatusCode
}

func waitFor(t *testing.T, d time.Duration, f func() bool) bool {
	deadline := time.Now().Add(d)
	for time.Now().Before(deadline) {
		if f() {
			return true
		}
		time.Sleep(100 * time.Millisecond)
	}
	return false
}

func TestControlAPIStatusAuthAndLogs(t *testing.T) {
	web, worker := setupFake(t)
	if err := startAll(); err != nil {
		t.Fatal(err)
	}
	setOverall("ready")
	if web.state != stReady || worker.state != stReady {
		t.Fatalf("stati: %s %s", web.state, worker.state)
	}
	token := randomToken()
	srv := httptest.NewServer(controlHandler(token))
	defer srv.Close()
	if c := get(t, srv, "/v1/status", "", nil); c != 401 {
		t.Fatalf("senza token: %d", c)
	}
	if c := get(t, srv, "/v1/status", "sbagliato", nil); c != 401 {
		t.Fatalf("token errato: %d", c)
	}
	// DNS rebinding: Host diverso da 127.0.0.1/localhost
	req, _ := http.NewRequest("GET", srv.URL+"/v1/status", nil)
	req.Host = "attacker.example:80"
	req.Header.Set("X-LACS-Token", token)
	r, _ := srv.Client().Do(req)
	if r.StatusCode != 403 {
		t.Fatalf("host estraneo: %d", r.StatusCode)
	}
	r.Body.Close()
	var st map[string]any
	if c := get(t, srv, "/v1/status", token, &st); c != 200 {
		t.Fatalf("status: %d", c)
	}
	if st["state"] != "ready" {
		t.Fatalf("stato complessivo: %v", st["state"])
	}
	svcs := st["services"].([]any)
	if len(svcs) != 2 || svcs[0].(map[string]any)["state"] != "ready" || svcs[0].(map[string]any)["pid"] == nil {
		t.Fatalf("servizi: %v", svcs)
	}
	var lg map[string]any
	get(t, srv, "/v1/logs/web?tail=5", token, &lg)
	if !strings.HasSuffix(lg["path"].(string), "web.log") {
		t.Fatalf("log: %v", lg)
	}
	if c := get(t, srv, "/v1/logs/..%2f..%2fsegreto", token, nil); c != 404 {
		t.Fatalf("log fuori elenco: %d", c)
	}
	var lgl map[string]any
	get(t, srv, "/v1/logs/launcher", token, &lgl)
	if lgl["name"] != "launcher" {
		t.Fatalf("log launcher: %v", lgl)
	}
}

func TestCrashIsRestartedAndManualRestart(t *testing.T) {
	web, worker := setupFake(t)
	if err := startAll(); err != nil {
		t.Fatal(err)
	}
	setOverall("ready")
	pid := worker.proc.Process.Pid
	killTree(pid)
	if !waitFor(t, 10*time.Second, func() bool {
		worker.mu.Lock()
		defer worker.mu.Unlock()
		return worker.proc != nil && worker.proc.Process.Pid != pid && worker.state == stReady
	}) {
		t.Fatalf("il worker non e stato riavviato: %s", worker.state)
	}
	if len(worker.restarts) != 1 || !strings.Contains(worker.lastError, "inaspettatamente") {
		t.Fatalf("restarts %d, errore %q", len(worker.restarts), worker.lastError)
	}
	token := randomToken()
	srv := httptest.NewServer(controlHandler(token))
	defer srv.Close()
	old := web.proc.Process.Pid
	if c := post(t, srv, "/v1/services/web/restart", token); c != 202 {
		t.Fatalf("restart: %d", c)
	}
	if !waitFor(t, 20*time.Second, func() bool {
		web.mu.Lock()
		defer web.mu.Unlock()
		return web.proc != nil && web.proc.Process.Pid != old && web.state == stReady
	}) {
		t.Fatalf("riavvio manuale non riuscito: %s %s", web.state, web.lastError)
	}
	if processAlive(old) {
		t.Fatal("il vecchio processo e ancora vivo")
	}
	if c := post(t, srv, "/v1/services/boh/restart", token); c != 404 {
		t.Fatalf("servizio sconosciuto: %d", c)
	}
}

func TestMissingRequiredServiceFails(t *testing.T) {
	setupFake(t)
	services = append(services, &Service{Name: "backend", Cmd: []string{filepath.Join(home, "manca", "python")}, state: stPending})
	err := startAll()
	if err == nil || !strings.Contains(err.Error(), "INSTALLA.bat") {
		t.Fatalf("errore atteso: %v", err)
	}
	if services[2].state != stMissing {
		t.Fatalf("stato: %s", services[2].state)
	}
	st := statusPayload()
	if st["state"] == "ready" {
		t.Fatal("non deve risultare pronto")
	}
}

func TestRecoverOrphansOnlyOwnProcesses(t *testing.T) {
	setupFake(t)
	tools := filepath.Join(home, "tools")
	_ = os.MkdirAll(tools, 0o755)
	own := filepath.Join(tools, "sleep")
	b, _ := os.ReadFile("/bin/sleep")
	_ = os.WriteFile(own, b, 0o755)
	mine := exec.Command(own, "300")
	foreign := exec.Command("/bin/sleep", "300")
	hideWindow(mine)
	hideWindow(foreign)
	_ = mine.Start()
	_ = foreign.Start()
	defer foreign.Process.Kill()
	defer mine.Process.Kill()
	go mine.Wait()
	go foreign.Wait()
	_ = os.WriteFile(filepath.Join(logsDir, "launcher.pids"), []byte(fmt.Sprintf("%d\n%d\n999999\n", mine.Process.Pid, foreign.Process.Pid)), 0o644)
	if n := recoverOrphans(); n != 1 {
		t.Fatalf("orfani arrestati: %d", n)
	}
	if !waitFor(t, 5*time.Second, func() bool { return !processAlive(mine.Process.Pid) }) {
		t.Fatal("il processo orfano dello Studio e ancora vivo")
	}
	if !processAlive(foreign.Process.Pid) {
		t.Fatal("un processo estraneo e stato arrestato")
	}
	if _, err := os.Stat(filepath.Join(logsDir, "launcher.pids")); err == nil {
		t.Fatal("launcher.pids doveva essere rimosso")
	}
	if recovery["unclean_previous"] != true {
		t.Fatal("chiusura anomala non registrata")
	}
}

func TestShutdownStopsEverything(t *testing.T) {
	web, worker := setupFake(t)
	if err := startAll(); err != nil {
		t.Fatal(err)
	}
	p1, p2 := web.proc.Process.Pid, worker.proc.Process.Pid
	token := randomToken()
	exited := make(chan int, 1)
	exitFn = func(c int) { exited <- c }
	srv := httptest.NewServer(controlHandler(token))
	defer srv.Close()
	if c := post(t, srv, "/v1/shutdown", token); c != 202 {
		t.Fatalf("shutdown: %d", c)
	}
	select {
	case c := <-exited:
		if c != 0 {
			t.Fatalf("codice di uscita %d", c)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("arresto non completato")
	}
	if !waitFor(t, 5*time.Second, func() bool { return !processAlive(p1) && !processAlive(p2) }) {
		t.Fatal("processi ancora vivi dopo l'arresto")
	}
	if overall() != "stopped" {
		t.Fatalf("stato: %s", overall())
	}
}

func TestParentWatch(t *testing.T) {
	setupFake(t)
	parent := exec.Command("/bin/sleep", "1")
	_ = parent.Start()
	go parent.Wait()
	exited := make(chan int, 1)
	exitFn = func(c int) { exited <- c }
	go watchParent(parent.Process.Pid)
	select {
	case <-exited:
	case <-time.After(10 * time.Second):
		t.Fatal("il launcher non si e accorto della chiusura dell'app desktop")
	}
}

func TestOwnedBy(t *testing.T) {
	roots := []string{"/data/tools", "/app"}
	if !ownedBy("/data/tools/venvs/app/bin/python", roots) || ownedBy("/data/toolsX/x", roots) || ownedBy("/usr/bin/python", roots) {
		t.Fatal("ownedBy")
	}
}

func TestOfflineEnv(t *testing.T) {
	setupFake(t)
	settings.Offline = true
	defer func() { settings.Offline = false }()
	lock = Lock{Components: map[string]LockEntry{}}
	appRoot = t.TempDir()
	buildServices()
	for _, s := range services {
		found := false
		for _, e := range s.Env {
			if e == "HF_HUB_OFFLINE=1" {
				found = true
			}
		}
		if !found {
			t.Fatalf("%s senza HF_HUB_OFFLINE", s.Name)
		}
	}
}

func TestComfyArgsDropsDirectml(t *testing.T) {
	got := strings.Join(comfyArgs([]string{"--listen", "127.0.0.1", "--directml", "--port", "8188", "--directml", "1", "--directml=0", "--cpu"}), " ")
	if got != "--listen 127.0.0.1 --port 8188 --cpu" {
		t.Fatalf("argomenti: %q", got)
	}
}

func TestComfyStaleSkipsServiceAndSchedulesRepair(t *testing.T) {
	if !comfyStale(LockEntry{Backend: "directml"}) || !comfyStale(LockEntry{LaunchArgs: []string{"--directml"}}) {
		t.Fatal("DirectML doveva risultare da riparare")
	}
	if comfyStale(LockEntry{Backend: "rocm", LaunchArgs: []string{"--force-fp16"}}) {
		t.Fatal("ROCm non va riparato")
	}
}
