// Local AI Creative Studio - applicazione desktop (sez. 24, P10).
//
// Desktop UI (WebView2 su Windows) -> Tauri/Rust -> Process Supervisor (StudioLauncher -desktop)
// -> FastAPI -> worker -> Ollama / ComfyUI / FFmpeg / Godot.
//
// L'app avvia il supervisore senza finestre di console, mostra l'avanzamento dei servizi, apre lo Studio
// nella propria finestra (nessun browser), resta nell'area di notifica, gestisce i guasti (servizio caduto,
// backend non raggiungibile, supervisore terminato) con riavvii e log, e alla chiusura arresta tutto in ordine.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use lacs_desktop_core::{self as core, DesktopSettings, Exit, Supervisor};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::NewWindowResponse;
use tauri::{
    AppHandle, Manager, RunEvent, State, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
    WindowEvent,
};

struct Desk {
    home: PathBuf,
    settings: Mutex<DesktopSettings>,
    sup: Mutex<Option<Arc<Supervisor>>>,
    phase: Mutex<String>,
    error: Mutex<Option<String>>,
    app_url: Mutex<Option<String>>,
    showing_studio: AtomicBool,
    auto_status: AtomicBool,
    quitting: AtomicBool,
    launch_gen: Mutex<u64>,
}

impl Desk {
    fn set_phase(&self, p: &str, err: Option<String>) {
        *self.phase.lock().unwrap() = p.to_string();
        *self.error.lock().unwrap() = err;
    }
    fn sup(&self) -> Option<Arc<Supervisor>> {
        self.sup.lock().unwrap().clone()
    }
    fn app_url(&self) -> Option<String> {
        self.app_url.lock().unwrap().clone()
    }
}

fn local_page(view: &str) -> Url {
    #[cfg(windows)]
    let base = "http://tauri.localhost/index.html";
    #[cfg(not(windows))]
    let base = "tauri://localhost/index.html";
    Url::parse(&format!("{base}?view={view}")).unwrap()
}

fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

fn show_main(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

fn open_external(target: &str) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _ = std::process::Command::new("rundll32")
            .args(["url.dll,FileProtocolHandler", target])
            .creation_flags(0x0800_0000)
            .spawn();
    }
    #[cfg(target_os = "macos")]
    let _ = std::process::Command::new("open").arg(target).spawn();
    #[cfg(all(unix, not(target_os = "macos")))]
    let _ = std::process::Command::new("xdg-open").arg(target).spawn();
}

fn navigate(app: &AppHandle, url: Url, studio: bool) {
    let d = app.state::<Desk>();
    d.showing_studio.store(studio, Ordering::SeqCst);
    if let Some(w) = main_window(app) {
        let _ = w.navigate(url);
    }
}

fn open_studio_window(app: &AppHandle) -> Result<(), String> {
    let url = app
        .state::<Desk>()
        .app_url()
        .ok_or("Lo Studio non e ancora pronto")?;
    let u = Url::parse(&format!("{url}/")).map_err(|e| e.to_string())?;
    navigate(app, u, true);
    Ok(())
}

// ------------------------------------------------------------------------------------------------ supervisore
fn exe_dir() -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_default()
}

/// Avvia (o riavvia) il supervisore in un thread e porta la finestra sullo Studio quando e pronto.
fn launch(app: AppHandle) {
    let d = app.state::<Desk>();
    let gen = {
        let mut g = d.launch_gen.lock().unwrap();
        *g += 1;
        *g
    };
    d.set_phase("starting", None);
    *d.app_url.lock().unwrap() = None;
    std::thread::spawn(move || {
        let d = app.state::<Desk>();
        let Some(launcher) = core::find_launcher(&exe_dir()) else {
            d.set_phase(
                "error",
                Some(format!(
                    "StudioLauncher non trovato accanto a {}: reinstalla con INSTALLA.bat",
                    exe_dir().display()
                )),
            );
            return;
        };
        let sup = match Supervisor::spawn(&launcher, &[], Duration::from_secs(30)) {
            Ok(s) => Arc::new(s),
            Err(e) => {
                d.set_phase("error", Some(e.to_string()));
                return;
            }
        };
        *d.sup.lock().unwrap() = Some(sup.clone());
        let res = sup.wait_ready(Duration::from_secs(900), |s| {
            if !s.app_url.is_empty() {
                *d.app_url.lock().unwrap() = Some(s.app_url.clone());
            }
        });
        if *d.launch_gen.lock().unwrap() != gen || d.quitting.load(Ordering::SeqCst) {
            return;
        }
        match res {
            Ok(s) if s.ready() => {
                d.set_phase("running", None);
                let a = app.clone();
                let _ = app.run_on_main_thread(move || {
                    let _ = open_studio_window(&a);
                });
            }
            Ok(s) => d.set_phase(
                "failed",
                Some(if s.error.is_empty() {
                    "Alcuni servizi non sono partiti".into()
                } else {
                    s.error
                }),
            ),
            Err(e) => d.set_phase("error", Some(e.to_string())),
        }
    });
}

/// Sorveglianza continua: supervisore terminato, backend non piu raggiungibile mentre si usa lo Studio.
fn watchdog(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(3));
        let d = app.state::<Desk>();
        if d.quitting.load(Ordering::SeqCst) {
            return;
        }
        let Some(sup) = d.sup() else { continue };
        match sup.poll_exit() {
            Exit::Exited(Some(0)) => {
                // spegnimento chiesto dallo Studio (Sistema > Spegni): l'app si chiude con lui
                d.quitting.store(true, Ordering::SeqCst);
                save_window(&app);
                app.exit(0);
                return;
            }
            Exit::Exited(code) => {
                if *d.phase.lock().unwrap() != "error" {
                    d.set_phase("error", Some(format!("Il supervisore dei processi si e chiuso inaspettatamente (codice {code:?}). Vedi il log del launcher.")));
                    *d.sup.lock().unwrap() = None;
                    let a = app.clone();
                    let _ =
                        app.run_on_main_thread(move || navigate(&a, local_page("status"), false));
                }
                continue;
            }
            Exit::Running => {}
        }
        if let Ok(s) = sup.control.status() {
            let backend_ok = s
                .services
                .iter()
                .any(|x| x.name == "backend" && (x.state == "ready" || x.state == "external"));
            if s.ready() && *d.phase.lock().unwrap() != "running" {
                d.set_phase("running", None);
            }
            if !backend_ok && d.showing_studio.load(Ordering::SeqCst) {
                // lo Studio non e piu raggiungibile: si mostra lo stato dei servizi (il supervisore lo riavvia)
                d.set_phase(
                    "degraded",
                    Some("Il backend non risponde: il supervisore lo sta riavviando".into()),
                );
                d.auto_status.store(true, Ordering::SeqCst);
                let a = app.clone();
                let _ = app.run_on_main_thread(move || navigate(&a, local_page("status"), false));
            } else if backend_ok && s.ready() && d.auto_status.swap(false, Ordering::SeqCst) {
                // tornato disponibile: si rientra da soli nello Studio
                d.set_phase("running", None);
                let a = app.clone();
                let _ = app.run_on_main_thread(move || {
                    let _ = open_studio_window(&a);
                });
            }
        }
    });
}

fn save_window(app: &AppHandle) {
    let d = app.state::<Desk>();
    let mut s = d.settings.lock().unwrap().clone();
    if let Some(w) = main_window(app) {
        s.maximized = w.is_maximized().unwrap_or(s.maximized);
        if !s.maximized {
            if let (Ok(size), Ok(scale)) = (w.inner_size(), w.scale_factor()) {
                let l = size.to_logical::<f64>(scale);
                s.width = l.width;
                s.height = l.height;
            }
        }
    }
    let s = s.sanitized();
    let _ = s.save(&d.home);
    *d.settings.lock().unwrap() = s;
}

/// Uscita ordinata: pagina di chiusura, arresto dei servizi tramite il supervisore, poi fine dell'app.
fn quit(app: &AppHandle) {
    let d = app.state::<Desk>();
    if d.quitting.swap(true, Ordering::SeqCst) {
        return;
    }
    save_window(app);
    show_main(app);
    navigate(app, local_page("closing"), false);
    let a = app.clone();
    std::thread::spawn(move || {
        if let Some(sup) = a.state::<Desk>().sup() {
            sup.shutdown(Duration::from_secs(25));
        }
        a.exit(0);
    });
}

// ------------------------------------------------------------------------------------------------ comandi
fn err<E: ToString>(e: E) -> String {
    e.to_string()
}

#[tauri::command]
fn desktop_state(d: State<'_, Desk>) -> Value {
    let status = d.sup().and_then(|s| s.control.status_raw().ok());
    json!({
        "phase": *d.phase.lock().unwrap(),
        "error": *d.error.lock().unwrap(),
        "status": status,
        "app_url": d.app_url(),
        "home": d.home.to_string_lossy(),
        "settings": *d.settings.lock().unwrap(),
        "version": env!("CARGO_PKG_VERSION"),
        "quitting": d.quitting.load(Ordering::SeqCst),
    })
}

#[tauri::command]
fn open_studio(app: AppHandle) -> Result<(), String> {
    open_studio_window(&app)
}

#[tauri::command]
fn restart_service(d: State<'_, Desk>, name: String) -> Result<Value, String> {
    d.sup()
        .ok_or("Supervisore non attivo")?
        .control
        .restart(&name)
        .map_err(err)
}

#[tauri::command]
fn retry_all(app: AppHandle, d: State<'_, Desk>) -> Result<Value, String> {
    match d.sup() {
        Some(s) if s.poll_exit() == Exit::Running => {
            d.set_phase("starting", None);
            let r = s.control.retry().map_err(err)?;
            let a = app.clone();
            std::thread::spawn(move || {
                let d = a.state::<Desk>();
                if let Some(s) = d.sup() {
                    if let Ok(st) = s.wait_ready(Duration::from_secs(600), |_| {}) {
                        if st.ready() {
                            d.set_phase("running", None);
                            let b = a.clone();
                            let _ = a.run_on_main_thread(move || {
                                let _ = open_studio_window(&b);
                            });
                        } else {
                            d.set_phase("failed", Some(st.error));
                        }
                    }
                }
            });
            Ok(r)
        }
        _ => {
            launch(app);
            Ok(json!({"ok": true, "relaunched": true}))
        }
    }
}

#[tauri::command]
fn read_log(d: State<'_, Desk>, name: String, tail: Option<u32>) -> Result<Value, String> {
    let tail = tail.unwrap_or(200).min(2000);
    if let Some(s) = d.sup() {
        if let Ok(v) = s.control.logs(&name, tail) {
            return Ok(v);
        }
    }
    // supervisore non attivo: si legge direttamente il file (solo nomi semplici)
    if !name
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
    {
        return Err("nome non valido".into());
    }
    let path = d.home.join("logs").join(format!("{name}.log"));
    let text = std::fs::read_to_string(&path).unwrap_or_default();
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(tail as usize);
    Ok(json!({"name": name, "path": path, "lines": &lines[start..]}))
}

#[tauri::command]
fn open_logs(d: State<'_, Desk>) {
    let dir = d.home.join("logs");
    let _ = std::fs::create_dir_all(&dir);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _ = std::process::Command::new("explorer")
            .arg(&dir)
            .creation_flags(0x0800_0000)
            .spawn();
    }
    #[cfg(not(windows))]
    open_external(&dir.to_string_lossy());
}

#[tauri::command]
fn open_in_browser(d: State<'_, Desk>) -> Result<(), String> {
    let u = d.app_url().ok_or("Lo Studio non e ancora pronto")?;
    open_external(&u);
    Ok(())
}

#[tauri::command]
fn set_close_to_tray(d: State<'_, Desk>, value: bool) -> Result<(), String> {
    let mut s = d.settings.lock().unwrap();
    s.close_to_tray = value;
    s.save(&d.home).map_err(err)
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    quit(&app);
}

// ------------------------------------------------------------------------------------------------ avvio
fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Apri lo Studio", true, None::<&str>)?;
    let status = MenuItem::with_id(app, "status", "Stato dei servizi", true, None::<&str>)?;
    let browser = MenuItem::with_id(app, "browser", "Apri nel browser", true, None::<&str>)?;
    let logs = MenuItem::with_id(app, "logs", "Cartella dei log", true, None::<&str>)?;
    let restart = MenuItem::with_id(
        app,
        "restart",
        "Riavvia i servizi non attivi",
        true,
        None::<&str>,
    )?;
    let quit_i = MenuItem::with_id(app, "quit", "Esci e arresta i servizi", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let sep2 = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(
        app,
        &[
            &open, &status, &sep, &browser, &logs, &restart, &sep2, &quit_i,
        ],
    )?;
    let mut tb = TrayIconBuilder::with_id("lacs")
        .tooltip("Local AI Creative Studio")
        .menu(&menu)
        .show_menu_on_left_click(false);
    if let Some(icon) = app.default_window_icon() {
        tb = tb.icon(icon.clone());
    }
    tb.on_menu_event(|app, ev| match ev.id.as_ref() {
        "open" => {
            show_main(app);
            if app.state::<Desk>().app_url().is_some() {
                let _ = open_studio_window(app);
            }
        }
        "status" => {
            show_main(app);
            navigate(app, local_page("status"), false);
        }
        "browser" => {
            if let Some(u) = app.state::<Desk>().app_url() {
                open_external(&u);
            }
        }
        "logs" => open_logs(app.state::<Desk>()),
        "restart" => {
            show_main(app);
            navigate(app, local_page("status"), false);
            let _ = retry_all(app.clone(), app.state::<Desk>());
        }
        "quit" => quit(app),
        _ => {}
    })
    .on_tray_icon_event(|tray, ev| {
        if let TrayIconEvent::Click {
            button: MouseButton::Left,
            button_state: MouseButtonState::Up,
            ..
        } = ev
        {
            show_main(tray.app_handle());
        }
    })
    .build(app)?;
    Ok(())
}

/// Senza WebView2 (o con la finestra che non si apre) si ripiega sul launcher in finestra di console,
/// che avvia i servizi e apre lo Studio nel browser: l'utente non resta senza applicazione.
fn fallback_console(home: &std::path::Path, why: &str) {
    core::log_line(
        home,
        &format!("finestra desktop non disponibile ({why}): avvio del launcher in modo console"),
    );
    if let Some(l) = core::find_launcher(&exe_dir()) {
        let _ = std::process::Command::new(l).spawn();
    }
}

fn main() {
    let home = core::lacs_home();
    let settings = DesktopSettings::load(&home);
    core::log_line(
        &home,
        &format!("app desktop {} avviata", env!("CARGO_PKG_VERSION")),
    );
    let fallback_home = home.clone();
    let built = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            show_main(app)
        }))
        .manage(Desk {
            home,
            settings: Mutex::new(settings),
            sup: Mutex::new(None),
            phase: Mutex::new("starting".into()),
            error: Mutex::new(None),
            app_url: Mutex::new(None),
            showing_studio: AtomicBool::new(false),
            auto_status: AtomicBool::new(false),
            quitting: AtomicBool::new(false),
            launch_gen: Mutex::new(0),
        })
        .invoke_handler(tauri::generate_handler![
            desktop_state,
            open_studio,
            restart_service,
            retry_all,
            read_log,
            open_logs,
            open_in_browser,
            set_close_to_tray,
            quit_app
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            let s = app.state::<Desk>().settings.lock().unwrap().clone();
            let nav = handle.clone();
            let win = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Local AI Creative Studio")
                .inner_size(s.width, s.height)
                .min_inner_size(960.0, 640.0)
                .maximized(s.maximized)
                .visible(true)
                .on_navigation(move |url| {
                    let app_url = nav.state::<Desk>().app_url();
                    if core::is_internal_url(url.as_str(), app_url.as_deref()) {
                        return true;
                    }
                    if core::is_external_url(url.as_str()) {
                        open_external(url.as_str());
                    }
                    false
                })
                // link con target=_blank (PDF, export, siti esterni): si aprono nel browser di sistema
                .on_new_window(|url, _features| {
                    if core::is_external_url(url.as_str()) {
                        open_external(url.as_str());
                    }
                    NewWindowResponse::Deny
                })
                .build()?;
            let _ = win.set_focus();
            build_tray(&handle)?;
            launch(handle.clone());
            watchdog(handle.clone());
            // collaudo automatico (solo prove): chiusura ordinata dopo N secondi
            if let Some(secs) = std::env::var("LACS_DESKTOP_AUTOQUIT")
                .ok()
                .and_then(|v| v.parse::<u64>().ok())
            {
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_secs(secs));
                    let h = handle.clone();
                    let _ = handle.run_on_main_thread(move || quit(&h));
                });
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let app = window.app_handle();
                let d = app.state::<Desk>();
                if d.quitting.load(Ordering::SeqCst) {
                    return;
                }
                api.prevent_close();
                if d.settings.lock().unwrap().close_to_tray {
                    save_window(app);
                    let _ = window.hide();
                } else {
                    quit(app);
                }
            }
        })
        .build(tauri::generate_context!());
    let app = match built {
        Ok(a) => a,
        Err(e) => {
            fallback_console(&fallback_home, &e.to_string());
            return;
        }
    };
    app.run(|app, ev| {
        if let RunEvent::ExitRequested { api, code, .. } = ev {
            // uscita chiesta dal sistema (disconnessione, spegnimento): prima si arrestano i servizi
            let d = app.state::<Desk>();
            if !d.quitting.load(Ordering::SeqCst) && code.is_none() {
                api.prevent_exit();
                quit(app);
            }
        }
    });
}
