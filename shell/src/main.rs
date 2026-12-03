//! Dubstudio window (Rust + Tauri).
//!
//! The window is native Rust; the work (YouTube download, Whisper transcription, translation, Premiere export)
//! stays in the Python engine, started here as a hidden child process:
//!
//!   1. shows the splash page bundled in the .exe;
//!   2. starts `dubstudio.exe --backend` (installed: `backend\` next to this .exe; from source: the
//!      `DUBSTUDIO_PYTHON` interpreter running `dubstudio.py`);
//!   3. the engine prints `@@dub {"ready": {"port", "token"}}`; the window opens http://127.0.0.1:<port>;
//!   4. the engine asks for what only a window can do (`pick_files`, `restart`) on the same pipe and gets the
//!      answer on its stdin;
//!   5. closing the window closes the engine's stdin, and the engine exits.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, RunEvent, Url, WebviewWindow};

#[derive(Default)]
struct Engine {
    child: Mutex<Option<Child>>,
    stdin: Mutex<Option<ChildStdin>>,
    closing: AtomicBool,
}

impl Engine {
    fn answer(&self, msg: Value) {
        if let Some(stdin) = self.stdin.lock().unwrap().as_mut() {
            let _ = writeln!(stdin, "{msg}");
            let _ = stdin.flush();
        }
    }

    /// Close stdin (the engine exits on its own), then make sure it is gone.
    fn stop(&self) {
        self.closing.store(true, Ordering::SeqCst);
        self.stdin.lock().unwrap().take();
        if let Some(mut child) = self.child.lock().unwrap().take() {
            for _ in 0..30 {
                if let Ok(Some(_)) = child.try_wait() {
                    return;
                }
                thread::sleep(std::time::Duration::from_millis(100));
            }
            let _ = child.kill();
        }
    }
}

fn data_dir() -> PathBuf {
    let base = std::env::var_os("APPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);
    base.join("DubStudio")
}

/// Installed: `<this exe's folder>\backend\dubstudio-backend.exe`.
/// From source: set DUBSTUDIO_PYTHON (and optionally DUBSTUDIO_ROOT, the project folder).
fn engine_command() -> Command {
    let mut cmd = if let Some(python) = std::env::var_os("DUBSTUDIO_PYTHON") {
        let root = std::env::var_os("DUBSTUDIO_ROOT")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(".."));
        let mut c = Command::new(python);
        c.arg(root.join("dubstudio.py")).current_dir(root);
        c
    } else {
        let dir = std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().map(|d| d.to_path_buf()))
            .unwrap_or_default()
            .join("backend");
        let mut c = Command::new(dir.join("dubstudio-backend.exe"));
        c.current_dir(dir);
        c
    };
    cmd.arg("--backend");
    for a in std::env::args().skip(1) {
        cmd.arg(a); // e.g. --no-update
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console behind the app
    }
    cmd
}

fn show_error(win: &WebviewWindow, text: &str) {
    let text = serde_json::to_string(text).unwrap_or_default();
    let _ = win.eval(&format!(
        "(() => {{ const t = {text}; const e = document.getElementById('err'); \
         if (e) {{ e.textContent = t; e.style.display = 'block'; document.querySelector('.spin').style.display = 'none'; \
         document.getElementById('msg').style.display = 'none'; }} else {{ alert(t); }} }})()"
    ));
}

fn pick_files(win: &WebviewWindow, msg: &Value) -> Vec<String> {
    let mut dialog = rfd::FileDialog::new().set_parent(win);
    for f in msg["filters"].as_array().into_iter().flatten() {
        let name = f[0].as_str().unwrap_or("");
        let exts: Vec<&str> = f[1].as_array().into_iter().flatten().filter_map(|e| e.as_str()).collect();
        if !exts.is_empty() {
            dialog = dialog.add_filter(name, &exts);
        }
    }
    let picked = if msg["multiple"].as_bool().unwrap_or(false) {
        dialog.pick_files().unwrap_or_default()
    } else {
        dialog.pick_file().into_iter().collect()
    };
    picked.into_iter().map(|p| p.to_string_lossy().into_owned()).collect()
}

fn start_engine(app: AppHandle, win: WebviewWindow, engine: Arc<Engine>) -> Result<(), String> {
    let logs = data_dir().join("logs");
    let _ = std::fs::create_dir_all(&logs);
    let log = std::fs::File::create(logs.join("motor.log")).map(Stdio::from).unwrap_or_else(|_| Stdio::null());

    let mut child = engine_command()
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(log)
        .spawn()
        .map_err(|e| format!("Não foi possível iniciar o motor do Dubstudio ({e}). Reinstale o app."))?;
    let stdout = child.stdout.take().expect("piped stdout");
    *engine.stdin.lock().unwrap() = child.stdin.take();
    *engine.child.lock().unwrap() = Some(child);

    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            let Some(body) = line.strip_prefix("@@dub ") else { continue };
            let Ok(msg) = serde_json::from_str::<Value>(body) else { continue };
            if let Some(ready) = msg.get("ready") {
                let url = format!(
                    "http://127.0.0.1:{}/index.html#t={}",
                    ready["port"].as_u64().unwrap_or(0),
                    ready["token"].as_str().unwrap_or("")
                );
                if let Ok(url) = Url::parse(&url) {
                    let _ = win.navigate(url);
                }
            } else if msg["kind"] == "pick_files" {
                let (win, engine, req) = (win.clone(), engine.clone(), msg["req"].clone());
                thread::spawn(move || {
                    let files = pick_files(&win, &msg);
                    engine.answer(json!({ "res": req, "files": files }));
                });
            } else if msg["cmd"] == "restart" {
                engine.stop();
                app.restart();
            }
        }
        // stdout closed: the engine is gone
        if !engine.closing.load(Ordering::SeqCst) {
            let log = data_dir().join("logs").join("motor.log");
            show_error(
                &win,
                &format!("O motor do Dubstudio parou. Feche e abra o app de novo. Detalhes em {}", log.display()),
            );
        }
    });
    Ok(())
}

fn main() {
    let engine = Arc::new(Engine::default());
    let for_setup = engine.clone();
    let app = tauri::Builder::default()
        .setup(move |app| {
            let win = app.get_webview_window("main").expect("main window");
            if let Err(e) = start_engine(app.handle().clone(), win.clone(), for_setup.clone()) {
                show_error(&win, &e);
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Dubstudio: falha ao abrir a janela");
    app.run(move |_, event| {
        if let RunEvent::Exit = event {
            engine.stop();
        }
    });
}
