//! Nucleo dell'app desktop (sez. 24, P10): avvio e controllo del Process Supervisor (StudioLauncher in modo
//! desktop), lettura dello stato dei servizi, log, riavvii, arresto ordinato, impostazioni della finestra e
//! regole di navigazione. Non dipende da Tauri, cosi si prova anche senza interfaccia grafica.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

/// Cartella dei dati dello Studio, con le stesse regole del launcher e del backend.
pub fn lacs_home() -> PathBuf {
    if let Some(h) = std::env::var_os("LACS_HOME") {
        return PathBuf::from(h);
    }
    if cfg!(windows) {
        let base = std::env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                PathBuf::from(std::env::var_os("USERPROFILE").unwrap_or_default())
                    .join("AppData")
                    .join("Local")
            });
        return base.join("LocalAICreativeStudio");
    }
    if let Some(x) = std::env::var_os("XDG_DATA_HOME") {
        return PathBuf::from(x).join("local-ai-creative-studio");
    }
    PathBuf::from(std::env::var_os("HOME").unwrap_or_default())
        .join(".local/share/local-ai-creative-studio")
}

/// Percorso di StudioLauncher accanto all'eseguibile dell'app (bin/ della release).
pub fn find_launcher(exe_dir: &Path) -> Option<PathBuf> {
    let name = if cfg!(windows) {
        "StudioLauncher.exe"
    } else {
        "StudioLauncher"
    };
    if let Some(p) = std::env::var_os("LACS_LAUNCHER") {
        let p = PathBuf::from(p);
        if p.is_file() {
            return Some(p);
        }
    }
    [exe_dir.join(name), exe_dir.join("bin").join(name)]
        .into_iter()
        .find(|p| p.is_file())
}

/// Riga nel log dell'app desktop (logs/desktop.log nella cartella dei dati).
pub fn log_line(home: &Path, msg: &str) {
    use std::io::Write;
    let dir = home.join("logs");
    let _ = std::fs::create_dir_all(&dir);
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("desktop.log"))
    {
        let t = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let _ = writeln!(f, "[{t}] {msg}");
    }
}

pub fn random_token() -> String {
    let mut b = [0u8; 24];
    getrandom::getrandom(&mut b).expect("generatore casuale non disponibile");
    b.iter().map(|x| format!("{x:02x}")).collect()
}

// ------------------------------------------------------------------------------------------------ impostazioni
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct DesktopSettings {
    /// Chiudendo la finestra l'app resta nell'area di notifica (i servizi continuano a girare).
    pub close_to_tray: bool,
    pub width: f64,
    pub height: f64,
    pub maximized: bool,
}

impl Default for DesktopSettings {
    fn default() -> Self {
        Self {
            close_to_tray: false,
            width: 1440.0,
            height: 900.0,
            maximized: true,
        }
    }
}

impl DesktopSettings {
    pub fn file(home: &Path) -> PathBuf {
        home.join("desktop.json")
    }

    pub fn load(home: &Path) -> Self {
        std::fs::read_to_string(Self::file(home))
            .ok()
            .and_then(|s| serde_json::from_str::<Self>(s.trim_start_matches('\u{feff}')).ok())
            .map(|s| s.sanitized())
            .unwrap_or_default()
    }

    pub fn sanitized(mut self) -> Self {
        if !self.width.is_finite() || self.width < 800.0 {
            self.width = 1440.0;
        }
        if !self.height.is_finite() || self.height < 600.0 {
            self.height = 900.0;
        }
        self
    }

    pub fn save(&self, home: &Path) -> std::io::Result<()> {
        std::fs::create_dir_all(home)?;
        let f = Self::file(home);
        let tmp = f.with_extension("tmp");
        std::fs::write(&tmp, serde_json::to_vec_pretty(self).unwrap())?;
        std::fs::rename(tmp, f)
    }
}

// ------------------------------------------------------------------------------------------------ navigazione
/// La finestra mostra solo l'interfaccia dell'app (pagine interne) e il backend locale;
/// ogni altro indirizzo si apre nel browser di sistema.
pub fn is_internal_url(url: &str, app_url: Option<&str>) -> bool {
    let lower = url.to_ascii_lowercase();
    if lower.starts_with("tauri://localhost")
        || lower.starts_with("http://tauri.localhost")
        || lower.starts_with("https://tauri.localhost")
        || lower.starts_with("about:blank")
        || lower.starts_with("data:")
        || lower.starts_with("blob:")
    {
        return true;
    }
    match app_url {
        Some(base) => {
            let base = base.trim_end_matches('/').to_ascii_lowercase();
            lower == base
                || lower.starts_with(&(base.clone() + "/"))
                || lower.starts_with(&(base + "?"))
        }
        None => false,
    }
}

pub fn is_external_url(url: &str) -> bool {
    let l = url.to_ascii_lowercase();
    l.starts_with("http://") || l.starts_with("https://") || l.starts_with("mailto:")
}

// ------------------------------------------------------------------------------------------------ supervisore
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct ServiceStatus {
    pub name: String,
    pub state: String,
    #[serde(default)]
    pub optional: bool,
    #[serde(default)]
    pub managed: bool,
    #[serde(default)]
    pub pid: Option<u32>,
    #[serde(default)]
    pub restarts: u32,
    #[serde(default)]
    pub last_error: Option<String>,
    #[serde(default)]
    pub log: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Status {
    pub state: String,
    #[serde(default)]
    pub error: String,
    #[serde(default)]
    pub app_url: String,
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub logs_dir: String,
    #[serde(default)]
    pub services: Vec<ServiceStatus>,
    #[serde(default)]
    pub recovery: Value,
    #[serde(default)]
    pub events: Value,
}

impl Status {
    pub fn ready(&self) -> bool {
        self.state == "ready"
    }
}

#[derive(Debug)]
pub enum Error {
    LauncherMissing(PathBuf),
    Spawn(String),
    Handshake(String),
    Http(String),
    NotRunning,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Error::LauncherMissing(p) => write!(
                f,
                "StudioLauncher non trovato in {}: reinstalla con INSTALLA.bat",
                p.display()
            ),
            Error::Spawn(e) => write!(f, "Avvio del supervisore non riuscito: {e}"),
            Error::Handshake(e) => write!(f, "Il supervisore non ha risposto all'avvio: {e}"),
            Error::Http(e) => write!(f, "Supervisore non raggiungibile: {e}"),
            Error::NotRunning => write!(f, "Supervisore non avviato"),
        }
    }
}

impl std::error::Error for Error {}

/// Client dell'API di controllo del supervisore.
#[derive(Clone)]
pub struct Control {
    pub url: String,
    token: String,
    agent: ureq::Agent,
}

impl Control {
    pub fn new(url: &str, token: &str) -> Self {
        let agent = ureq::AgentBuilder::new()
            .timeout(Duration::from_secs(5))
            .build();
        Self {
            url: url.trim_end_matches('/').to_string(),
            token: token.to_string(),
            agent,
        }
    }

    fn req(&self, method: &str, path: &str) -> ureq::Request {
        self.agent
            .request(method, &format!("{}{}", self.url, path))
            .set("X-LACS-Token", &self.token)
    }

    fn json(&self, method: &str, path: &str) -> Result<Value, Error> {
        let r = if method == "POST" {
            self.req(method, path).send_string("")
        } else {
            self.req(method, path).call()
        };
        match r {
            Ok(r) => r
                .into_json::<Value>()
                .map_err(|e| Error::Http(e.to_string())),
            Err(ureq::Error::Status(code, r)) => {
                let body = r.into_string().unwrap_or_default();
                Err(Error::Http(format!("HTTP {code}: {body}")))
            }
            Err(e) => Err(Error::Http(e.to_string())),
        }
    }

    pub fn status(&self) -> Result<Status, Error> {
        let v = self.json("GET", "/v1/status")?;
        serde_json::from_value(v).map_err(|e| Error::Http(e.to_string()))
    }

    pub fn status_raw(&self) -> Result<Value, Error> {
        self.json("GET", "/v1/status")
    }

    pub fn logs(&self, name: &str, tail: u32) -> Result<Value, Error> {
        if !name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
        {
            return Err(Error::Http("nome di servizio non valido".into()));
        }
        self.json("GET", &format!("/v1/logs/{name}?tail={tail}"))
    }

    pub fn restart(&self, name: &str) -> Result<Value, Error> {
        if !name
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
        {
            return Err(Error::Http("nome di servizio non valido".into()));
        }
        self.json("POST", &format!("/v1/services/{name}/restart"))
    }

    pub fn retry(&self) -> Result<Value, Error> {
        self.json("POST", "/v1/retry")
    }

    pub fn shutdown(&self) -> Result<Value, Error> {
        self.json("POST", "/v1/shutdown")
    }
}

/// Supervisore avviato dall'app: processo figlio + client di controllo.
pub struct Supervisor {
    child: Mutex<Option<Child>>,
    pub control: Control,
    pub launcher: PathBuf,
}

/// Esito del controllo sul processo del supervisore.
#[derive(Debug, PartialEq)]
pub enum Exit {
    Running,
    Exited(Option<i32>),
}

impl Supervisor {
    /// Avvia StudioLauncher in modo desktop, legato a questo processo (se l'app termina, il supervisore arresta
    /// tutti i servizi), e attende la riga di avvio con l'indirizzo dell'API di controllo.
    pub fn spawn(
        launcher: &Path,
        extra_env: &[(&str, &str)],
        timeout: Duration,
    ) -> Result<Self, Error> {
        if !launcher.is_file() {
            return Err(Error::LauncherMissing(launcher.to_path_buf()));
        }
        let token = random_token();
        let mut cmd = Command::new(launcher);
        cmd.arg("-desktop")
            .arg("-parent-pid")
            .arg(std::process::id().to_string());
        cmd.env("LACS_CONTROL_TOKEN", &token);
        for (k, v) in extra_env {
            cmd.env(k, v);
        }
        cmd.stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        if let Some(dir) = launcher.parent() {
            cmd.current_dir(dir);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        let mut child = cmd.spawn().map_err(|e| Error::Spawn(e.to_string()))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| Error::Handshake("stdout non disponibile".into()))?;
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let mut r = BufReader::new(stdout);
            let mut line = String::new();
            let res = r.read_line(&mut line).map(|_| line.clone());
            let _ = tx.send(res);
            // si continua a leggere (e scartare) per non bloccare il supervisore su una pipe piena
            let mut sink = String::new();
            while r.read_line(&mut sink).map(|n| n > 0).unwrap_or(false) {
                sink.clear();
            }
        });
        let line = match rx.recv_timeout(timeout) {
            Ok(Ok(l)) if !l.trim().is_empty() => l,
            Ok(Ok(_)) => {
                let _ = child.kill();
                return Err(Error::Handshake(
                    "il supervisore si e chiuso subito (vedi logs/launcher.log)".into(),
                ));
            }
            Ok(Err(e)) => {
                let _ = child.kill();
                return Err(Error::Handshake(e.to_string()));
            }
            Err(_) => {
                let _ = child.kill();
                return Err(Error::Handshake(
                    "nessuna risposta entro il tempo limite".into(),
                ));
            }
        };
        let v: Value = serde_json::from_str(line.trim())
            .map_err(|e| Error::Handshake(format!("{e}: {line}")))?;
        if v["event"] != "control" {
            let _ = child.kill();
            return Err(Error::Handshake(
                v["error"]
                    .as_str()
                    .unwrap_or("risposta inattesa")
                    .to_string(),
            ));
        }
        let url = v["url"]
            .as_str()
            .ok_or_else(|| Error::Handshake("indirizzo mancante".into()))?;
        Ok(Self {
            child: Mutex::new(Some(child)),
            control: Control::new(url, &token),
            launcher: launcher.to_path_buf(),
        })
    }

    pub fn pid(&self) -> Option<u32> {
        self.child.lock().unwrap().as_ref().map(|c| c.id())
    }

    pub fn poll_exit(&self) -> Exit {
        let mut g = self.child.lock().unwrap();
        match g.as_mut() {
            None => Exit::Exited(None),
            Some(c) => match c.try_wait() {
                Ok(None) => Exit::Running,
                Ok(Some(s)) => Exit::Exited(s.code()),
                Err(_) => Exit::Exited(None),
            },
        }
    }

    /// Attende che lo Studio sia pronto (o fallito) chiamando `on_status` a ogni lettura.
    pub fn wait_ready(
        &self,
        timeout: Duration,
        mut on_status: impl FnMut(&Status),
    ) -> Result<Status, Error> {
        let t0 = Instant::now();
        let mut last_err = Error::NotRunning;
        while t0.elapsed() < timeout {
            if let Exit::Exited(code) = self.poll_exit() {
                return Err(Error::Spawn(format!(
                    "il supervisore e terminato (codice {code:?})"
                )));
            }
            match self.control.status() {
                Ok(s) => {
                    on_status(&s);
                    if s.state == "ready" || s.state == "failed" {
                        return Ok(s);
                    }
                }
                Err(e) => last_err = e,
            }
            std::thread::sleep(Duration::from_millis(300));
        }
        Err(last_err)
    }

    /// Arresto ordinato: il supervisore chiude il backend (sessione chiusa correttamente) e gli altri servizi.
    /// Se non termina entro il limite, il processo viene terminato (il supervisore stesso, alla morte del padre,
    /// arresterebbe comunque i servizi).
    pub fn shutdown(&self, timeout: Duration) -> Exit {
        let _ = self.control.shutdown();
        let t0 = Instant::now();
        while t0.elapsed() < timeout {
            if let Exit::Exited(c) = self.poll_exit() {
                return Exit::Exited(c);
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let mut g = self.child.lock().unwrap();
        if let Some(c) = g.as_mut() {
            let _ = c.kill();
            let _ = c.wait();
        }
        Exit::Exited(None)
    }
}

impl Drop for Supervisor {
    fn drop(&mut self) {
        if let Ok(mut g) = self.child.lock() {
            if let Some(c) = g.as_mut() {
                if let Ok(None) = c.try_wait() {
                    let _ = c.kill();
                    let _ = c.wait();
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn internal_urls() {
        let app = Some("http://127.0.0.1:8080");
        assert!(is_internal_url("http://127.0.0.1:8080/", app));
        assert!(is_internal_url(
            "http://127.0.0.1:8080/static/book.html?project=1",
            app
        ));
        assert!(is_internal_url("tauri://localhost/index.html", None));
        assert!(is_internal_url("http://tauri.localhost/index.html", None));
        assert!(!is_internal_url("http://127.0.0.1:80800/", app));
        assert!(!is_internal_url("http://127.0.0.1:8080.evil.com/", app));
        assert!(!is_internal_url("https://huggingface.co/", app));
        assert!(!is_internal_url("http://127.0.0.1:8080/", None));
        assert!(is_external_url("https://example.com") && !is_external_url("file:///c:/x"));
    }

    #[test]
    fn settings_roundtrip_and_sanitize() {
        let dir = std::env::temp_dir().join(format!("lacs-desk-{}", random_token()));
        assert_eq!(DesktopSettings::load(&dir), DesktopSettings::default());
        let s = DesktopSettings {
            close_to_tray: true,
            width: 1200.0,
            height: 700.0,
            maximized: false,
        };
        s.save(&dir).unwrap();
        assert_eq!(DesktopSettings::load(&dir), s);
        std::fs::write(
            DesktopSettings::file(&dir),
            "\u{feff}{\"width\": 10, \"close_to_tray\": true}",
        )
        .unwrap();
        let l = DesktopSettings::load(&dir);
        assert!(l.close_to_tray && l.width == 1440.0);
        std::fs::write(DesktopSettings::file(&dir), "non json").unwrap();
        assert_eq!(DesktopSettings::load(&dir), DesktopSettings::default());
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn token_is_random_hex() {
        let a = random_token();
        assert_eq!(a.len(), 48);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, random_token());
    }

    #[test]
    fn missing_launcher() {
        match Supervisor::spawn(
            Path::new("/non/esiste/StudioLauncher"),
            &[],
            Duration::from_secs(1),
        ) {
            Err(Error::LauncherMissing(_)) => {}
            other => panic!("atteso LauncherMissing, {:?}", other.err()),
        }
    }

    #[test]
    fn rejects_bad_service_names() {
        let c = Control::new("http://127.0.0.1:9", "x");
        assert!(c.logs("../../segreto", 10).is_err());
        assert!(c.restart("a/b").is_err());
    }
}
