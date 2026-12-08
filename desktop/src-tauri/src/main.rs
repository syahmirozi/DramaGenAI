// DramaGenAI desktop shell: starts the Python backend (python -m app.desktop), shows a splash until it
// answers, then opens the app in the window. The app itself asks "this PC or your servers" on start.
// Closing the window stops the backend and the local engines (Ollama, ComfyUI) it started.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use tauri::{Manager, RunEvent, Url};

const PORT: u16 = 8000;
const START_TIMEOUT: Duration = Duration::from_secs(120);
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct Backend(Mutex<Option<Child>>);

/// Project root: DRAMAGEN_ROOT, else the first parent of the exe that holds backend/app (dev builds
/// live in desktop/src-tauri/target), else the source tree this was built from.
fn root_dir() -> PathBuf {
    if let Ok(r) = std::env::var("DRAMAGEN_ROOT") {
        return PathBuf::from(r);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(d) = exe.ancestors().find(|d| d.join("backend").join("app").is_dir()) {
            return d.to_path_buf();
        }
    }
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..")
}

/// Backend interpreter: DRAMAGEN_PYTHON, else backend\.venv (Python 3.10, see AGENTS.md).
fn python(root: &Path) -> PathBuf {
    std::env::var("DRAMAGEN_PYTHON")
        .map(PathBuf::from)
        .unwrap_or_else(|_| root.join("backend").join(".venv").join("Scripts").join("python.exe"))
}

/// Minimal HTTP request to the local backend; returns the status code.
fn http(method: &str, path: &str) -> Option<u16> {
    let mut s = TcpStream::connect_timeout(&([127, 0, 0, 1], PORT).into(), Duration::from_secs(2)).ok()?;
    s.set_read_timeout(Some(Duration::from_secs(15))).ok()?;
    write!(s, "{method} {path} HTTP/1.0\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n").ok()?;
    let mut buf = [0u8; 64];
    let n = s.read(&mut buf).ok()?;
    std::str::from_utf8(&buf[..n]).ok()?.split_whitespace().nth(1)?.parse().ok()
}

/// The data folder: DRAMAGEN_HOME, else the one the user chose (config.HOME_POINTER:
/// %APPDATA%\DramaGenAI\home.json {"home": ...}), else `default`. Same rule as the backend's config.ROOT.
fn data_home(default: PathBuf) -> PathBuf {
    if let Ok(h) = std::env::var("DRAMAGEN_HOME") {
        return PathBuf::from(h);
    }
    let pointer = std::env::var("APPDATA").map(PathBuf::from).unwrap_or_default().join("DramaGenAI").join("home.json");
    fs::read_to_string(pointer).ok()
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .and_then(|v| v.get("home").and_then(|h| h.as_str()).map(PathBuf::from))
        .unwrap_or(default)
}

/// Installed app: the bundled backend exe (resources/backend). From source: backend\.venv python -m app.desktop.
/// Logs go to <data folder>\logs either way.
fn start_backend(bundled: Option<PathBuf>) -> Result<Option<Child>, String> {
    if http("GET", "/api/health") == Some(200) {
        return Ok(None); // a backend is already running (dev): use it, don't own it
    }
    let (mut cmd, logs, what) = match bundled {
        Some(exe) => {
            // same folder as the backend's data (config.ROOT); not the install folder
            let home = data_home(std::env::var("USERPROFILE").map(PathBuf::from).unwrap_or_else(|_| PathBuf::from(".")).join("DramaGenAI"));
            let mut c = Command::new(&exe);
            c.current_dir(exe.parent().unwrap_or(Path::new(".")));
            (c, home.join("logs"), exe)
        }
        None => {
            let root = root_dir();
            let py = python(&root);
            if !py.is_file() {
                return Err(format!("Python not found: {}\nSet DRAMAGEN_PYTHON or create backend\\.venv.", py.display()));
            }
            let mut c = Command::new(&py);
            c.args(["-m", "app.desktop"]).current_dir(root.join("backend"));
            (c, data_home(root.clone()).join("logs"), py)
        }
    };
    let _ = fs::create_dir_all(&logs);
    let log = OpenOptions::new().create(true).append(true).open(logs.join("api.log")).map_err(|e| e.to_string())?;
    let err = log.try_clone().map_err(|e| e.to_string())?;
    cmd.stdout(Stdio::from(log)).stderr(Stdio::from(err));
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd.spawn().map(Some).map_err(|e| format!("could not start {}: {e}", what.display()))
}

fn stop_backend(child: Option<Child>) {
    let _ = http("POST", "/api/runtime/shutdown"); // stops Ollama/ComfyUI if the app started them
    if let Some(mut c) = child {
        #[cfg(windows)]
        {
            let _ = Command::new("taskkill")
                .args(["/PID", &c.id().to_string(), "/T", "/F"])
                .creation_flags(CREATE_NO_WINDOW)
                .status();
        }
        let _ = c.kill();
        let _ = c.wait();
    }
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let bundled = app.path().resource_dir().ok()
                .map(|d| d.join("backend").join("dramagen-backend.exe"))
                .filter(|p| p.is_file());
            let window = app.get_webview_window("main").expect("main window");
            match start_backend(bundled) {
                Err(e) => {
                    app.manage(Backend(Mutex::new(None)));
                    let w = window.clone();
                    thread::spawn(move || {
                        thread::sleep(Duration::from_millis(800)); // let the splash load first
                        let _ = w.eval(&format!("showError({:?})", e));
                    });
                }
                Ok(child) => {
                    app.manage(Backend(Mutex::new(child)));
                    thread::spawn(move || {
                        let t0 = Instant::now();
                        while t0.elapsed() < START_TIMEOUT {
                            if http("GET", "/api/health") == Some(200) {
                                let url = Url::parse(&format!("http://127.0.0.1:{PORT}/")).expect("url");
                                let _ = window.navigate(url);
                                return;
                            }
                            thread::sleep(Duration::from_millis(500));
                        }
                        let _ = window.eval("showError('The backend did not answer within 2 minutes. See logs/api.log.')");
                    });
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building DramaGenAI");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<Backend>() {
                let child = state.0.lock().map(|mut g| g.take()).unwrap_or(None);
                stop_backend(child);
            }
        }
    });
}
