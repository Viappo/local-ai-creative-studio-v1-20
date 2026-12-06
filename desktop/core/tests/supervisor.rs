//! Prova con il supervisore vero e il backend vero (impostare LACS_TEST_LAUNCHER, LACS_TEST_PYTHON e
//! LACS_TEST_APP_ROOT; senza queste variabili la prova viene saltata).

use lacs_desktop_core::*;
use std::path::PathBuf;
use std::time::Duration;

fn env(k: &str) -> Option<String> {
    std::env::var(k).ok().filter(|v| !v.is_empty())
}

fn free_port() -> u16 {
    std::net::TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port()
}

#[test]
fn supervisor_lifecycle_with_real_backend() {
    let (Some(launcher), Some(python), Some(root)) = (
        env("LACS_TEST_LAUNCHER"),
        env("LACS_TEST_PYTHON"),
        env("LACS_TEST_APP_ROOT"),
    ) else {
        eprintln!("prova saltata: variabili LACS_TEST_* non impostate");
        return;
    };
    let home = std::env::temp_dir().join(format!("lacs-desktop-{}", random_token()));
    std::fs::create_dir_all(home.join("tools")).unwrap();
    let port = free_port();
    std::fs::write(
        home.join("settings.json"),
        format!("{{\"services\":{{\"app_host\":\"127.0.0.1\",\"app_port\":{port}}}}}"),
    )
    .unwrap();
    std::fs::write(
        home.join("tools/components.lock.json"),
        serde_json::json!({"release": "test", "components": {"app-venv": {"python": python}}})
            .to_string(),
    )
    .unwrap();
    let home_s = home.to_string_lossy().to_string();
    let sup = Supervisor::spawn(
        &PathBuf::from(launcher),
        &[
            ("LACS_HOME", home_s.as_str()),
            ("LACS_APP_ROOT", root.as_str()),
        ],
        Duration::from_secs(20),
    )
    .expect("avvio del supervisore");
    let mut seen = vec![];
    let st = sup
        .wait_ready(Duration::from_secs(90), |s| seen.push(s.state.clone()))
        .expect("stato");
    assert!(st.ready(), "stato {:?} {}", st.state, st.error);
    assert!(seen.iter().any(|s| s == "ready"));
    assert_eq!(st.app_url, format!("http://127.0.0.1:{port}"));
    assert!(is_internal_url(
        &format!("{}/static/book.html", st.app_url),
        Some(&st.app_url)
    ));
    let h: serde_json::Value = ureq::get(&format!("{}/api/system/health", st.app_url))
        .call()
        .unwrap()
        .into_json()
        .unwrap();
    assert_eq!(h["ok"], true);

    // un token sbagliato viene rifiutato
    let bad = Control::new(&sup.control.url, "sbagliato");
    assert!(bad.status().is_err());

    // riavvio del worker e lettura dei log
    let old = st.services.iter().find(|s| s.name == "worker").unwrap().pid;
    sup.control.restart("worker").unwrap();
    let mut ok = false;
    for _ in 0..100 {
        let s = sup.control.status().unwrap();
        let w = s.services.iter().find(|s| s.name == "worker").unwrap();
        if w.pid.is_some() && w.pid != old && w.state == "ready" {
            ok = true;
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(ok, "il worker non e stato riavviato");
    let lg = sup.control.logs("launcher", 50).unwrap();
    assert!(lg["lines"]
        .as_array()
        .unwrap()
        .iter()
        .any(|l| l.as_str().unwrap_or("").contains("riavvio richiesto")));

    // arresto ordinato
    assert_eq!(sup.shutdown(Duration::from_secs(30)), Exit::Exited(Some(0)));
    assert!(!home.join("logs/launcher.pids").exists());
    assert!(
        !home.join("logs/backend.session").exists(),
        "la sessione del backend doveva chiudersi correttamente"
    );
    let _ = std::fs::remove_dir_all(home);
}
