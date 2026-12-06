pub mod manifest;
mod network;
mod transaction;
pub mod worker;

use crate::{api_error::ApiError, engine};
use manifest::SignedRelease;
use serde::Serialize;
use std::{path::PathBuf, sync::{Mutex, atomic::Ordering}};
use tauri::{AppHandle, Manager};

#[derive(Default)]
pub struct UpdaterState {
    gate:tokio::sync::Mutex<()>,
    offer:Mutex<Option<SignedRelease>>,
}

#[derive(Serialize)]
pub struct UpdateInfo { version:String, notes:String }

#[derive(Serialize)]
#[serde(rename_all="camelCase")]
pub struct UpdateCheck { current_version:String, update:Option<UpdateInfo> }

fn failure(message:impl Into<String>)->ApiError { ApiError::new("update_error",message) }

pub fn check_now()->Result<UpdateCheck,String> {
    let release=network::check(env!("CARGO_PKG_VERSION"))?;
    Ok(UpdateCheck {current_version:env!("CARGO_PKG_VERSION").into(),update:release.map(|r|UpdateInfo{version:r.manifest.version,notes:r.manifest.notes})})
}

#[tauri::command]
pub async fn check_update(app:AppHandle)->Result<UpdateCheck,ApiError> {
    let state=app.state::<UpdaterState>();
    let _guard=state.gate.lock().await;
    if app.state::<engine::EngineState>().exiting.load(Ordering::SeqCst) { return Err(ApiError::new_conflict("O Emissor está encerrando.")); }
    let release=tauri::async_runtime::spawn_blocking(||network::check(env!("CARGO_PKG_VERSION")))
        .await.map_err(|_|ApiError::internal())?.map_err(failure)?;
    let update=release.as_ref().map(|r|UpdateInfo{version:r.manifest.version.clone(),notes:r.manifest.notes.clone()});
    *state.offer.lock().map_err(|_|ApiError::internal())?=release;
    Ok(UpdateCheck {current_version:env!("CARGO_PKG_VERSION").into(),update})
}

struct Prepared { directory:tempfile::TempDir, ticket:PathBuf }

fn prepare(release:SignedRelease)->Result<Prepared,String> {
    let root=worker::updates_root()?;
    std::fs::create_dir_all(&root).map_err(|_|"Não foi possível preparar a pasta de atualização.".to_string())?;
    let directory=tempfile::Builder::new().prefix("transaction-").tempdir_in(root).map_err(|_|"Não foi possível criar a pasta de atualização.".to_string())?;
    let candidate=directory.path().join("candidate.exe");
    network::download(&release,&candidate)?;
    worker::validate_runtime(&candidate,&release.manifest.version)?;
    let target=std::env::current_exe().map_err(|_|"Executável atual indisponível.")?.canonicalize().map_err(|_|"Executável atual inválido.")?;
    let ticket=worker::prepare_helper(directory.path(),&target,&release)?;
    Ok(Prepared{directory,ticket})
}

#[tauri::command]
pub async fn install_update(app:AppHandle)->Result<(),ApiError> {
    let state=app.state::<UpdaterState>();
    let _guard=state.gate.try_lock().map_err(|_|ApiError::new_conflict("A atualização já está sendo consultada ou preparada. Aguarde."))?;
    if engine::working(&app) || app.state::<engine::EngineState>().exiting.load(Ordering::SeqCst) {
        return Err(ApiError::new_conflict("Conclua a tarefa em andamento antes de atualizar."));
    }
    let release=state.offer.lock().map_err(|_|ApiError::internal())?.clone()
        .ok_or_else(||ApiError::new_conflict("Consulte as atualizações antes de instalar."))?;
    let prepared=tauri::async_runtime::spawn_blocking(move||prepare(release)).await.map_err(|_|ApiError::internal())?.map_err(failure)?;
    engine::shutdown_for_update(&app).await?;
    let path=prepared.ticket.clone();
    let result=tauri::async_runtime::spawn_blocking(move||worker::start_helper(&path)).await;
    match result {
        Ok(Ok(()))=>{ let _=prepared.directory.keep(); app.exit(0); Ok(()) },
        other=>{
            app.state::<engine::EngineState>().exiting.store(false,Ordering::SeqCst);
            Err(match other {Ok(Err(message))=>failure(message),_=>ApiError::internal()})
        }
    }
}
