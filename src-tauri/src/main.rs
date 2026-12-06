#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api_error;
mod engine;
mod payload;
mod updater;

use api_error::ApiError;
use std::{path::PathBuf, sync::atomic::Ordering};
use tauri::{AppHandle, Manager, WindowEvent};
use tauri_plugin_dialog::{DialogExt, FilePath, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

fn selected_path(selection: Option<FilePath>) -> Result<Option<String>, ApiError> {
    selection
        .map(|path| {
            path.into_path()
                .map(|p| p.to_string_lossy().into_owned())
                .map_err(|_| ApiError::internal())
        })
        .transpose()
}

#[tauri::command]
async fn pick_directory(
    app: AppHandle,
    default_path: Option<String>,
) -> Result<Option<String>, ApiError> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut picker = app.dialog().file();
        if let Some(path) = default_path.map(PathBuf::from).filter(|path| path.is_dir()) {
            picker = picker.set_directory(path);
        }
        selected_path(picker.blocking_pick_folder())
    })
    .await
    .map_err(|_| ApiError::internal())?
}

#[tauri::command]
async fn pick_credentials_bundle(app: AppHandle) -> Result<Option<String>, ApiError> {
    tauri::async_runtime::spawn_blocking(move || {
        selected_path(
            app.dialog()
                .file()
                .add_filter("Credenciais do Tri7", &["tri7cred"])
                .blocking_pick_file(),
        )
    })
    .await
    .map_err(|_| ApiError::internal())?
}

#[tauri::command]
async fn open_path(app: AppHandle, path: String) -> Result<(), ApiError> {
    let selected = PathBuf::from(&path);
    let pdf = selected
        .extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("pdf"));
    if !selected.is_absolute() || !(selected.is_dir() || (pdf && selected.is_file())) {
        return Err(ApiError::invalid_request(
            "Selecione uma pasta ou um documento PDF do Emissor.",
        ));
    }
    app.opener()
        .open_path(path, None::<String>)
        .map_err(|_| ApiError::invalid_request("Não foi possível abrir o documento ou a pasta."))
}

#[tauri::command]
fn open_portal(app: AppHandle, url: String) -> Result<(), ApiError> {
    let parsed = url::Url::parse(&url)
        .map_err(|_| ApiError::invalid_request("Endereço de portal inválido."))?;
    if !matches!(parsed.scheme(), "http" | "https")
        || parsed.host_str().is_none()
        || !parsed.username().is_empty()
        || parsed.password().is_some()
    {
        return Err(ApiError::invalid_request("Endereço de portal inválido."));
    }
    app.opener()
        .open_url(url, None::<String>)
        .map_err(|_| ApiError::invalid_request("Não foi possível abrir o portal no navegador."))
}

fn main() {
    let arguments:Vec<_>=std::env::args_os().skip(1).collect();
    if arguments.first().is_some_and(|v|v=="--apply-update") && arguments.len()==2 {
        let path=PathBuf::from(&arguments[1]);
        if let Err(error)=updater::worker::run(&path) {
            updater::worker::report_error(&path,&error);
            std::process::exit(1);
        }
        return;
    }
    if arguments.first().is_some_and(|v|v=="--check-updates") && arguments.len()==1 {
        match updater::check_now() {
            Ok(result)=>println!("{}",serde_json::to_string(&result).unwrap()),
            Err(error)=>{eprintln!("{error}"); std::process::exit(1);}
        }
        return;
    }
    let confirm=if arguments.first().is_some_and(|v|v=="--confirm-update") && arguments.len()==2 {Some(PathBuf::from(&arguments[1]))} else {None};
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--check-runtime")) {
        match payload::check_runtime() {
            Ok(report) => println!("{report}"),
            Err(error) => {
                eprintln!("{error}");
                std::process::exit(1);
            }
        }
        return;
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_opener::init())
        .manage(engine::EngineState::default())
        .manage(updater::UpdaterState::default())
        .setup(move |_app| {
            if let Some(path)=&confirm {
                updater::worker::confirm_startup(path).map_err(std::io::Error::other)?;
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            engine::open_engine,
            engine::request_engine,
            updater::check_update,
            updater::install_update,
            pick_directory,
            pick_credentials_bundle,
            open_path,
            open_portal
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let app = window.app_handle().clone();
                if app
                    .state::<engine::EngineState>()
                    .exiting
                    .swap(true, Ordering::SeqCst)
                {
                    return;
                }
                tauri::async_runtime::spawn(async move {
                    match engine::shutdown_for_exit(&app).await {
                        Ok(true) => app.exit(0),
                        Ok(false) => app
                            .state::<engine::EngineState>()
                            .exiting
                            .store(false, Ordering::SeqCst),
                        Err(error) => {
                            app.state::<engine::EngineState>()
                                .exiting
                                .store(false, Ordering::SeqCst);
                            app.dialog()
                                .message(error.message)
                                .title("Emissor TN")
                                .kind(MessageDialogKind::Warning)
                                .show(|_| {});
                        }
                    }
                });
            }
        })
        .run(tauri::generate_context!())
        .expect("Não foi possível abrir a janela do Emissor TN.");
}
