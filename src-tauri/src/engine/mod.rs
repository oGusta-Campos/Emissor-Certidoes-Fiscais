mod extension_clipboard;
mod framing;
mod protocol;

use crate::{api_error::ApiError, payload};
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{BufReader, Read, Write},
    process::{Child, Stdio},
    sync::{
        atomic::{AtomicBool, AtomicUsize, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use tauri::{AppHandle, Emitter, Manager};
use tauri_plugin_clipboard_manager::ClipboardExt;
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};
use tokio::sync::oneshot;

type Reply = oneshot::Sender<Result<Value, ApiError>>;

struct Instance {
    id: String,
    version: String,
    // O diretório temporário precisa sobreviver ao processo que executa os DLLs.
    runtime: Mutex<Option<tempfile::TempDir>>,
    child: Mutex<Child>,
    writer: std::sync::mpsc::SyncSender<Vec<u8>>,
    pending: Mutex<HashMap<String, Reply>>,
    exited: AtomicBool,
    broken: AtomicBool,
    closing: AtomicBool,
    busy: AtomicBool,
}

#[derive(Default)]
pub struct EngineState {
    entry: Mutex<Option<Arc<Instance>>>,
    lifecycle: tokio::sync::Mutex<()>,
    pub exiting: AtomicBool,
    active_requests: AtomicUsize,
}

struct RequestAdmission<'a>(&'a AtomicUsize);
impl Drop for RequestAdmission<'_> {
    fn drop(&mut self) { self.0.fetch_sub(1, Ordering::SeqCst); }
}

fn admit_request(state:&EngineState)->Result<RequestAdmission<'_>,ApiError> {
    state.active_requests.fetch_add(1,Ordering::SeqCst);
    let guard=RequestAdmission(&state.active_requests);
    if state.exiting.load(Ordering::SeqCst) { return Err(ApiError::new_conflict("O Emissor está encerrando ou preparando uma atualização.")); }
    Ok(guard)
}

fn reserve_update(state:&EngineState)->Result<(),ApiError> {
    if state.exiting.compare_exchange(false,true,Ordering::SeqCst,Ordering::SeqCst).is_err() {
        return Err(ApiError::new_conflict("O Emissor já está encerrando ou preparando uma atualização."));
    }
    if state.active_requests.load(Ordering::SeqCst)>0 {
        state.exiting.store(false,Ordering::SeqCst);
        return Err(ApiError::new_conflict("Conclua a tarefa em andamento antes de atualizar."));
    }
    Ok(())
}

pub fn working(app:&AppHandle)->bool {
    let state=app.state::<EngineState>();
    state.active_requests.load(Ordering::SeqCst)>0
        || current(app).ok().flatten().is_some_and(|entry|entry.busy.load(Ordering::SeqCst))
}

pub async fn shutdown_for_update(app:&AppHandle)->Result<(),ApiError> {
    let state=app.state::<EngineState>();
    let _lifecycle=state.lifecycle.lock().await;
    reserve_update(&state)?;
    let result=async {
        let Some(entry)=current(app)? else { return Ok(()); };
        if entry.busy.load(Ordering::SeqCst) || !entry.pending.lock().map_err(|_|ApiError::internal())?.is_empty() {
            return Err(ApiError::new_conflict("Conclua a tarefa em andamento antes de atualizar."));
        }
        let snapshot=request(&entry,"snapshot",json!({})).await?;
        if matches!(snapshot["operation"]["state"].as_str(),Some("running"|"cancelling")) {
            return Err(ApiError::new_conflict("Conclua a tarefa em andamento antes de atualizar."));
        }
        queue_shutdown(&entry);
        for _ in 0..900 {
            if entry.exited.load(Ordering::SeqCst) { return Ok(()); }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        Err(ApiError::new_conflict("O motor ainda está encerrando. Aguarde e tente atualizar novamente."))
    }.await;
    if result.is_err() { state.exiting.store(false,Ordering::SeqCst); }
    result
}

fn unavailable(message: &str) -> ApiError {
    ApiError {
        code: "engine_unavailable".into(),
        message: message.into(),
    }
}
fn event(app: &AppHandle, entry: &Instance, name: &str, data: Value) {
    let _ = app.emit(
        "emissor-engine-event",
        json!({"protocolVersion":1,"type":"event","instanceId":entry.id,"event":name,"data":data}),
    );
}
fn fail_pending(entry: &Instance, failure: &ApiError) {
    if let Ok(mut pending) = entry.pending.lock() {
        for (_, reply) in pending.drain() {
            let _ = reply.send(Err(failure.clone()));
        }
    }
}
fn queue_shutdown(entry: &Instance) {
    entry.closing.store(true, Ordering::SeqCst);
    let sender = entry.writer.clone();
    let bytes=serde_json::to_vec(&json!({"protocolVersion":1,"requestId":uuid::Uuid::new_v4().to_string(),"command":"shutdown","payload":{}})).expect("JSON shutdown is serializable");
    std::thread::spawn(move || {
        let _ = sender.send(bytes);
    });
}
fn transport_failure(app: &AppHandle, entry: &Instance, failure: ApiError) {
    if !entry.broken.swap(true, Ordering::SeqCst) {
        fail_pending(entry, &failure);
        queue_shutdown(entry);
        event(
            app,
            entry,
            "engine.failed",
            json!({"code":failure.code,"message":failure.message}),
        );
    }
}
fn update_busy(entry: &Instance, value: &Value) {
    let operation = value.get("operation").unwrap_or(value);
    if let Some(state) = operation.get("state").and_then(Value::as_str) {
        entry
            .busy
            .store(matches!(state, "running" | "cancelling"), Ordering::SeqCst);
    } else if value.get("operation").is_some_and(Value::is_null) {
        entry.busy.store(false, Ordering::SeqCst);
    }
}
async fn request(entry: &Arc<Instance>, command: &str, payload: Value) -> Result<Value, ApiError> {
    if command != "shutdown" && entry.closing.load(Ordering::SeqCst) {
        return Err(ApiError::new_conflict(
            "O Emissor está encerrando. Aguarde.",
        ));
    }
    if entry.exited.load(Ordering::SeqCst) || entry.broken.load(Ordering::SeqCst) {
        return Err(unavailable("O motor do Emissor foi interrompido. Confira o resultado da última operação antes de reiniciar."));
    }
    let request_id = uuid::Uuid::new_v4().to_string();
    let bytes = serde_json::to_vec(
        &json!({"protocolVersion":1,"requestId":request_id,"command":command,"payload":payload}),
    )
    .map_err(|_| ApiError::internal())?;
    if bytes.len() > framing::MAX_FRAME_BYTES {
        return Err(ApiError::invalid_request(
            "A solicitação ao Emissor excedeu o limite.",
        ));
    }
    let (sender, receiver) = oneshot::channel();
    {
        let mut pending = entry.pending.lock().map_err(|_| ApiError::internal())?;
        if pending.len() >= 32 {
            return Err(ApiError::new_conflict(
                "O Emissor tem muitas consultas pendentes. Aguarde um instante.",
            ));
        }
        pending.insert(request_id.clone(), sender);
    }
    if entry.writer.try_send(bytes).is_err() {
        entry
            .pending
            .lock()
            .map_err(|_| ApiError::internal())?
            .remove(&request_id);
        return Err(unavailable(
            "Não foi possível enviar a solicitação ao Emissor.",
        ));
    }
    let result = tokio::time::timeout(Duration::from_secs(120), receiver).await;
    entry
        .pending
        .lock()
        .map_err(|_| ApiError::internal())?
        .remove(&request_id);
    match result {
        Ok(Ok(result)) => result,
        Ok(Err(_)) => Err(unavailable("A comunicação com o Emissor foi interrompida.")),
        Err(_) => Err(ApiError { code:"operation_uncertain".into(),message:"O Emissor ainda não confirmou o resultado. Confira o andamento; a ação não será repetida automaticamente.".into() }),
    }
}

type Startup = (Arc<Instance>, oneshot::Receiver<Result<(), ApiError>>);

fn spawn_instance(app: AppHandle) -> Result<Startup, ApiError> {
    let data = app
        .path()
        .app_local_data_dir()
        .map_err(|_| ApiError::internal())?;
    let runtime = payload::extract(&data.join("runtime"))
        .map_err(|_| unavailable("Não foi possível preparar o motor local do Emissor TN."))?;
    let mut command = payload::command(runtime.path(), "--hub-engine");
    command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("SYNC_HUB_ENGINE_JOURNAL_PATH", data.join("operation.json"))
        .env("SYNC_HUB_ENGINE_LEASE_PATH", data.join("engine.lock"));
    if let Ok(desktop) = app.path().desktop_dir() {
        command.env("EMISSOR_TN_DESKTOP_DIR", desktop);
    }
    let mut child = command
        .spawn()
        .map_err(|_| unavailable("Não foi possível iniciar o motor do Emissor."))?;
    let mut stdin = child.stdin.take().ok_or_else(ApiError::internal)?;
    let stdout = child.stdout.take().ok_or_else(ApiError::internal)?;
    let mut stderr = child.stderr.take().ok_or_else(ApiError::internal)?;
    let (writer, messages) = std::sync::mpsc::sync_channel::<Vec<u8>>(32);
    let entry = Arc::new(Instance {
        id: uuid::Uuid::new_v4().to_string(),
        runtime: Mutex::new(Some(runtime)),
        version: env!("CARGO_PKG_VERSION").to_owned(),
        child: Mutex::new(child),
        writer,
        pending: Mutex::new(HashMap::new()),
        exited: AtomicBool::new(false),
        broken: AtomicBool::new(false),
        closing: AtomicBool::new(false),
        busy: AtomicBool::new(false),
    });
    let weak = Arc::downgrade(&entry);
    let writer_app = app.clone();
    std::thread::spawn(move || {
        while let Ok(bytes) = messages.recv() {
            if stdin
                .write_all(&bytes)
                .and_then(|_| stdin.write_all(b"\n"))
                .and_then(|_| stdin.flush())
                .is_err()
            {
                if let Some(e) = weak.upgrade() {
                    transport_failure(
                        &writer_app,
                        &e,
                        unavailable("A comunicação com o motor do Emissor foi interrompida."),
                    );
                }
                break;
            }
        }
    });
    // Drain stderr without exposing credentials or raw exception data to the UI.
    std::thread::spawn(move || {
        let mut buffer = [0; 4096];
        while stderr.read(&mut buffer).is_ok_and(|n| n > 0) {}
    });
    let (ready_tx, ready_rx) = oneshot::channel();
    let observed = entry.clone();
    let reader_app = app.clone();
    std::thread::spawn(move || {
        let mut reader = BufReader::new(stdout);
        let first = framing::read_frame(&mut reader)
            .ok()
            .and_then(|bytes| protocol::decode(&bytes).ok());
        match first {
            Some(protocol::Packet::Ready(version)) if version == observed.version => {
                let _ = ready_tx.send(Ok(()));
            }
            Some(protocol::Packet::Fatal(failure)) => {
                let _ = ready_tx.send(Err(failure.clone()));
                transport_failure(&reader_app, &observed, failure);
                return;
            }
            _ => {
                let failure = unavailable(
                    "O motor não confirmou uma versão compatível. Confira a instalação do Emissor.",
                );
                let _ = ready_tx.send(Err(failure.clone()));
                transport_failure(&reader_app, &observed, failure);
                return;
            }
        }
        loop {
            let packet = framing::read_frame(&mut reader)
                .ok()
                .and_then(|bytes| protocol::decode(&bytes).ok());
            match packet {
                Some(protocol::Packet::Response(id, result)) => {
                    if let Ok(value) = &result {
                        update_busy(&observed, value);
                    }
                    if let Ok(mut pending) = observed.pending.lock() {
                        if let Some(reply) = pending.remove(&id) {
                            let _ = reply.send(result);
                        }
                    }
                }
                Some(protocol::Packet::Event(name, data)) => {
                    update_busy(&observed, &data);
                    event(&reader_app, &observed, &name, data);
                }
                Some(protocol::Packet::Fatal(failure)) => {
                    transport_failure(&reader_app, &observed, failure);
                    return;
                }
                _ => {
                    if !observed.closing.load(Ordering::SeqCst) {
                        transport_failure(&reader_app,&observed,unavailable("O motor do Emissor parou de responder. Os comandos não serão repetidos automaticamente."));
                    }
                    return;
                }
            }
        }
    });
    let observed = entry.clone();
    let monitor_app = app.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_millis(250));
        let ended = observed
            .child
            .lock()
            .ok()
            .and_then(|mut c| c.try_wait().ok())
            .flatten();
        if let Some(status) = ended {
            if let Ok(mut runtime) = observed.runtime.lock() {
                runtime.take();
            }
            observed.exited.store(true, Ordering::SeqCst);
            let expected = observed.closing.load(Ordering::SeqCst)
                && !observed.broken.load(Ordering::SeqCst)
                && status.success();
            let failure = unavailable(if expected {
                "O motor do Emissor foi encerrado."
            } else {
                "O motor do Emissor foi encerrado inesperadamente. Confira os resultados antes de retomar."
            });
            fail_pending(&observed, &failure);
            if expected {
                event(
                    &monitor_app,
                    &observed,
                    "engine.closed",
                    json!({"code":"closed","message":failure.message}),
                );
            } else {
                transport_failure(&monitor_app, &observed, failure);
            }
            return;
        }
    });
    Ok((entry, ready_rx))
}

fn current(app: &AppHandle) -> Result<Option<Arc<Instance>>, ApiError> {
    let state = app.state::<EngineState>();
    let entry = state.entry.lock().map_err(|_| ApiError::internal())?;
    Ok(entry
        .as_ref()
        .filter(|e| !e.exited.load(Ordering::SeqCst))
        .cloned())
}

#[tauri::command]
pub async fn open_engine(app: AppHandle) -> Result<Value, ApiError> {
    let state = app.state::<EngineState>();
    let _opening = state.lifecycle.try_lock().map_err(|_| {
        ApiError::new_conflict("O Emissor está sendo inicializado ou encerrado. Aguarde.")
    })?;
    if state.exiting.load(Ordering::SeqCst) {
        return Err(ApiError::new_conflict("O Emissor está encerrando."));
    }

    let entry = if let Some(entry) = current(&app)? {
        entry
    } else {
        let handle = app.clone();
        let (entry, ready) = tauri::async_runtime::spawn_blocking(move || spawn_instance(handle))
            .await
            .map_err(|_| ApiError::internal())??;
        *state.entry.lock().map_err(|_| ApiError::internal())? = Some(entry.clone());
        let ready = match tokio::time::timeout(Duration::from_secs(45), ready).await {
            Ok(Ok(response)) => response,
            _ => Err(unavailable(
                "O motor não concluiu a inicialização. Confira se outro Emissor TN está aberto.",
            )),
        };
        if let Err(error) = ready {
            entry.closing.store(true, Ordering::SeqCst);
            // O motor ainda não aceitou operações do aplicativo.
            if let Ok(mut child) = entry.child.lock() {
                let _ = child.kill();
                let _ = child.wait();
            }
            if let Ok(mut runtime) = entry.runtime.lock() {
                runtime.take();
            }
            entry.exited.store(true, Ordering::SeqCst);
            return Err(error);
        }
        entry
    };
    let snapshot = request(&entry, "snapshot", json!({})).await?;
    Ok(json!({"instanceId": entry.id, "version": entry.version, "snapshot": snapshot}))
}

#[tauri::command]
pub async fn request_engine(
    app: AppHandle,
    command: String,
    payload: Value,
) -> Result<Value, ApiError> {
    let state=app.state::<EngineState>();
    let _admission=admit_request(&state)?;
    if command == "shutdown"
        || command.is_empty()
        || command.len() > 64
        || !command
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'.')
        || !payload.is_object()
    {
        return Err(ApiError::invalid_request(
            "Solicitação inválida ao Emissor.",
        ));
    }
    if app.state::<EngineState>().exiting.load(Ordering::SeqCst) {
        return Err(ApiError::new_conflict("O Emissor está encerrando."));
    }
    let entry =
        current(&app)?.ok_or_else(|| unavailable("O motor local ainda não está pronto."))?;
    let response = request(&entry, &command, payload).await?;
    if command == "extension.setup" {
        let clipboard_app=app.clone();
        return tauri::async_runtime::spawn_blocking(move || {
            extension_clipboard::complete_setup(response, |path| {
                clipboard_app.clipboard().write_text(path.to_owned()).map_err(|_| ())
            })
        })
        .await
        .map_err(|_| ApiError::internal())?;
    }
    Ok(response)
}

#[cfg(test)]
mod update_gate_tests {
    use super::*;

    #[test]
    fn an_accepted_request_prevents_update_and_an_update_blocks_new_requests() {
        let state=EngineState::default();
        let request=admit_request(&state).unwrap();
        assert!(reserve_update(&state).is_err());
        assert!(!state.exiting.load(Ordering::SeqCst));
        drop(request);
        assert!(reserve_update(&state).is_ok());
        assert!(admit_request(&state).is_err());
        assert_eq!(state.active_requests.load(Ordering::SeqCst),0);
    }
}

pub async fn shutdown_for_exit(app: &AppHandle) -> Result<bool, ApiError> {
    let state = app.state::<EngineState>();
    let _closing = state.lifecycle.lock().await;
    let Some(entry) = current(app)? else {
        return Ok(true);
    };

    let has_pending = !entry
        .pending
        .lock()
        .map_err(|_| ApiError::internal())?
        .is_empty();
    if !entry.closing.load(Ordering::SeqCst) && (has_pending || entry.busy.load(Ordering::SeqCst)) {
        let dialog = app.clone();
        let accepted = tauri::async_runtime::spawn_blocking(move || {
            dialog.dialog()
                .message("O Emissor está processando uma solicitação. Quer interrompê-la e aguardar o encerramento seguro?")
                .title("Encerrar Emissor TN")
                .buttons(MessageDialogButtons::YesNo)
                .blocking_show()
        })
        .await
        .map_err(|_| ApiError::internal())?;
        if !accepted {
            return Ok(false);
        }
    }

    if !entry.closing.swap(true, Ordering::SeqCst) {
        queue_shutdown(&entry);
    }
    for _ in 0..900 {
        if entry.exited.load(Ordering::SeqCst) {
            return Ok(true);
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    Err(ApiError::new_conflict(
        "O Emissor ainda está encerrando uma tarefa. Aguarde e tente fechar novamente.",
    ))
}
