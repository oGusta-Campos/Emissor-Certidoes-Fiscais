use super::{manifest::{self, SignedRelease}, transaction};
use serde::{Deserialize, Serialize};
use std::{fs, io::Write, path::{Path, PathBuf}, process::{Child, Command, Stdio}, thread, time::{Duration, Instant}};
use windows_sys::Win32::{Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0}, System::Threading::{OpenProcess, QueryFullProcessImageNameW, WaitForSingleObject, PROCESS_QUERY_LIMITED_INFORMATION}};
use std::cell::Cell;
use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Ticket {
    pub parent_pid: u32,
    pub target: PathBuf,
    pub document: String,
    pub signature: String,
}

pub fn updates_root() -> Result<PathBuf, String> {
    Ok(PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Pasta local do Windows indisponível.")?)
        .join("br.cartorio.emissortn").join("updates"))
}

fn checked_ticket_path(path:&Path) -> Result<PathBuf,String> {
    let path=path.canonicalize().map_err(|_|"Arquivo de atualização não encontrado.".to_string())?;
    let root=updates_root()?.canonicalize().map_err(|_|"Pasta de atualização não encontrada.".to_string())?;
    let parent=path.parent().ok_or("Pasta de atualização inválida.")?;
    if path.file_name().and_then(|v|v.to_str())!=Some("ticket.json")
        || parent.parent()!=Some(root.as_path())
        || !parent.file_name().is_some_and(|v|v.to_string_lossy().starts_with("transaction-")) {
        return Err("Local de atualização não autorizado.".into());
    }
    Ok(path)
}

fn read_ticket(path:&Path) -> Result<(PathBuf,Ticket,SignedRelease),String> {
    let path=checked_ticket_path(path)?;
    let bytes=fs::read(&path).map_err(|_|"Não foi possível ler a atualização.".to_string())?;
    if bytes.len()>manifest::MAX_MANIFEST_BYTES*2 { return Err("Arquivo de atualização inválido.".into()); }
    let ticket:Ticket=serde_json::from_slice(&bytes).map_err(|_|"Arquivo de atualização inválido.".to_string())?;
    let release=manifest::verify_release(&ticket.document,&ticket.signature,env!("CARGO_PKG_VERSION"))?
        .ok_or("A atualização não é mais recente que esta versão.")?;
    let target=ticket.target.canonicalize().map_err(|_|"Executável de destino não encontrado.".to_string())?;
    if target!=ticket.target || target.extension().is_none_or(|v|!v.eq_ignore_ascii_case("exe")) {
        return Err("Executável de destino inválido.".into());
    }
    manifest::verify_file(&path.parent().unwrap().join("candidate.exe"),&release.manifest)?;
    Ok((path,ticket,release))
}

struct ParentProcess(HANDLE);
impl Drop for ParentProcess { fn drop(&mut self) { unsafe { CloseHandle(self.0); } } }

impl ParentProcess {
    fn open(pid:u32,target:&Path)->Result<Self,String> {
        const SYNCHRONIZE:u32=0x00100000;
        let handle=unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,0,pid) };
        if handle.is_null() { return Err("O aplicativo original não está mais disponível.".into()); }
        let process=Self(handle);
        let mut path=vec![0u16;32768];
        let mut length=path.len() as u32;
        if unsafe { QueryFullProcessImageNameW(handle,0,path.as_mut_ptr(),&mut length) }==0 {
            return Err("Não foi possível conferir o aplicativo original.".into());
        }
        let image=PathBuf::from(String::from_utf16(&path[..length as usize]).map_err(|_|"Caminho do aplicativo inválido.")?);
        let image=image.canonicalize().map_err(|_|"Executável original não encontrado.".to_string())?;
        if !image.to_string_lossy().eq_ignore_ascii_case(&target.to_string_lossy()) {
            return Err("O processo original não corresponde ao executável de destino.".into());
        }
        Ok(process)
    }

    fn wait(&self)->Result<(),String> {
        if unsafe { WaitForSingleObject(self.0,90_000) }!=WAIT_OBJECT_0 {
            return Err("O aplicativo original não encerrou. Nenhum arquivo foi substituído.".into());
        }
        Ok(())
    }
}

fn hidden(command:&mut Command)->&mut Command {
    use std::os::windows::process::CommandExt;
    command.creation_flags(0x08000000)
}

pub fn validate_runtime(path:&Path,version:&str)->Result<(),String> {
    let mut command=Command::new(path);
    command.arg("--check-runtime").stdout(Stdio::piped()).stderr(Stdio::null());
    let mut child=hidden(&mut command).spawn().map_err(|_|"O novo executável não iniciou. A versão atual foi mantida.".to_string())?;
    let deadline=Instant::now()+Duration::from_secs(45);
    loop {
        if child.try_wait().map_err(|_|"Não foi possível validar o novo executável.")?.is_some() { break; }
        if Instant::now()>=deadline {
            let _=child.kill(); let _=child.wait();
            return Err("O novo executável não concluiu a verificação. A versão atual foi mantida.".into());
        }
        thread::sleep(Duration::from_millis(100));
    }
    let output=child.wait_with_output().map_err(|_|"Não foi possível validar o novo executável.".to_string())?;
    let report:serde_json::Value=serde_json::from_slice(&output.stdout).map_err(|_|"O novo executável retornou um diagnóstico inválido.".to_string())?;
    if !output.status.success() || report["version"]!=version || report["protocolVersion"]!=1 || report["qtLoaded"]!=false {
        return Err("O motor incluído na atualização não corresponde à versão anunciada.".into());
    }
    Ok(())
}

pub fn prepare_helper(directory:&Path,target:&Path,release:&SignedRelease)->Result<PathBuf,String> {
    let helper=directory.join("helper.exe");
    fs::copy(target,&helper).map_err(|_|"Não foi possível preparar o auxiliar de atualização.".to_string())?;
    let ticket=Ticket { parent_pid:std::process::id(),target:target.to_path_buf(),document:release.document.clone(),signature:release.signature.clone() };
    let path=directory.join("ticket.json");
    let mut file=fs::OpenOptions::new().write(true).create_new(true).open(&path).map_err(|_|"Não foi possível preparar a atualização.".to_string())?;
    file.write_all(&serde_json::to_vec(&ticket).map_err(|_|"Não foi possível preparar a atualização.")?).map_err(|_|"Não foi possível salvar os dados da atualização.")?;
    file.sync_all().map_err(|_|"Não foi possível concluir a preparação da atualização.")?;
    Ok(path)
}

pub fn start_helper(ticket:&Path)->Result<(),String> {
    let helper=ticket.parent().ok_or("Pasta de atualização inválida.")?.join("helper.exe");
    let mut command=Command::new(&helper);
    command.arg("--apply-update").arg(ticket).current_dir(ticket.parent().unwrap()).stdout(Stdio::null()).stderr(Stdio::null());
    let mut child=hidden(&mut command).spawn().map_err(|_|"Não foi possível iniciar o auxiliar de atualização.".to_string())?;
    let deadline=Instant::now()+Duration::from_secs(12);
    loop {
        if ticket.with_extension("ready").is_file() { return Ok(()); }
        if child.try_wait().map_err(|_|"Não foi possível acompanhar o auxiliar.")?.is_some() {
            return Err(fs::read_to_string(ticket.with_extension("error.txt")).unwrap_or_else(|_|"O auxiliar não confirmou a atualização. A versão atual foi mantida.".into()));
        }
        if Instant::now()>=deadline { let _=child.kill(); let _=child.wait(); return Err("O auxiliar não confirmou a atualização. A versão atual foi mantida.".into()); }
        thread::sleep(Duration::from_millis(100));
    }
}

fn start_and_confirm(target:&Path,ticket:&Path)->Result<(),String> {
    let marker=ticket.with_extension("started");
    let _=fs::remove_file(&marker);
    let mut command=Command::new(target);
    command.arg("--confirm-update").arg(ticket).current_dir(target.parent().ok_or("Pasta do aplicativo inválida.")?).stdout(Stdio::null()).stderr(Stdio::null());
    let mut child:Child=hidden(&mut command).spawn().map_err(|_|"O novo aplicativo não pôde ser aberto.".to_string())?;
    let deadline=Instant::now()+Duration::from_secs(25);
    loop {
        if marker.is_file() { return Ok(()); }
        if child.try_wait().map_err(|_|"Falha ao acompanhar o novo aplicativo.")?.is_some() { return Err("O novo aplicativo encerrou durante a inicialização.".into()); }
        if Instant::now()>=deadline { let _=child.kill(); let _=child.wait(); return Err("O novo aplicativo não confirmou a inicialização.".into()); }
        thread::sleep(Duration::from_millis(100));
    }
}

pub fn confirm_startup(ticket_path:&Path)->Result<(),String> {
    let path=checked_ticket_path(ticket_path)?;
    let bytes=fs::read(&path).map_err(|_|"Dados da atualização indisponíveis.".to_string())?;
    if bytes.len()>manifest::MAX_MANIFEST_BYTES*2 { return Err("Dados da atualização inválidos.".into()); }
    let ticket:Ticket=serde_json::from_slice(&bytes).map_err(|_|"Dados da atualização inválidos.".to_string())?;
    // The new process verifies the release as an upgrade from 0.0.0, then requires
    // its own compiled version and path to match the signed release and ticket.
    let release=manifest::verify_release(&ticket.document,&ticket.signature,"0.0.0")?.ok_or("Versão de atualização inválida.")?;
    let current=std::env::current_exe().map_err(|_|"Caminho do aplicativo indisponível.")?.canonicalize().map_err(|_|"Caminho do aplicativo inválido.")?;
    if release.manifest.version!=env!("CARGO_PKG_VERSION") || current!=ticket.target {
        return Err("A confirmação não corresponde ao aplicativo atualizado.".into());
    }
    manifest::verify_file(&current,&release.manifest)?;
    fs::write(path.with_extension("started"),b"started").map_err(|_|"Não foi possível confirmar a inicialização.".into())
}

pub fn run(ticket_path:&Path)->Result<(),String> {
    let (path,ticket,release)=read_ticket(ticket_path)?;
    let directory=path.parent().unwrap();
    let helper=std::env::current_exe().map_err(|_|"Auxiliar indisponível.")?.canonicalize().map_err(|_|"Auxiliar inválido.")?;
    if helper!=directory.join("helper.exe") { return Err("O auxiliar não corresponde a esta atualização.".into()); }
    let parent=ParentProcess::open(ticket.parent_pid,&ticket.target)?;
    fs::write(path.with_extension("ready"),b"ready").map_err(|_|"Não foi possível confirmar o auxiliar.")?;
    parent.wait()?;
    let started_new=Cell::new(false);
    let result=(|| {
    let candidate=directory.join("candidate.exe");
    manifest::verify_file(&candidate,&release.manifest)?;
    validate_runtime(&candidate,&release.manifest.version)?;
    let mut first=true;
    let backup=transaction::replace_and_restart(&candidate,&ticket.target,|file|manifest::verify_file(file,&release.manifest),|target| {
        if first { first=false; started_new.set(true); start_and_confirm(target,&path) }
        else {
            let mut command=Command::new(target);
            command.current_dir(target.parent().ok_or("Pasta do aplicativo inválida.")?);
            hidden(&mut command).spawn().map(|_|()).map_err(|_|"Não foi possível reabrir a versão anterior.".into())
        }
    })?;
    let _=fs::write(path.with_extension("completed"),backup.to_string_lossy().as_bytes());
    Ok(())
    })();
    let result=recover_after_exit(result,started_new.get(),|| {
        let mut command=Command::new(&ticket.target);
        command.current_dir(ticket.target.parent().ok_or("Pasta do aplicativo inválida.")?);
        hidden(&mut command).spawn().map(|_|()).map_err(|_|"Não foi possível reabrir automaticamente a versão anterior.".into())
    });
    if let Err(error)=&result {
        let message:Vec<u16>=format!("Não foi possível concluir a atualização.\n\n{error}\n\nNenhuma configuração ou documento foi removido.").encode_utf16().chain(Some(0)).collect();
        let title:Vec<u16>="Atualização do Emissor TN".encode_utf16().chain(Some(0)).collect();
        unsafe { MessageBoxW(std::ptr::null_mut(),message.as_ptr(),title.as_ptr(),MB_OK|MB_ICONERROR); }
    }
    result
}

pub fn report_error(ticket:&Path,error:&str) {
    if let Ok(path)=checked_ticket_path(ticket) { let _=fs::write(path.with_extension("error.txt"),error); }
}

fn recover_after_exit<T>(result:Result<T,String>, started_new:bool, restart_previous:impl FnOnce()->Result<(),String>)->Result<T,String> {
    match result {
        Err(error) if !started_new=>{
            match restart_previous() {
                Ok(())=>Err(format!("{error} A versão anterior foi reaberta.")),
                Err(recovery)=>Err(format!("{error} {recovery}")),
            }
        },
        other=>other,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn post_exit_validation_or_staging_failure_reopens_the_untouched_application() {
        let mut reopened=false;
        let result=recover_after_exit::<()>(Err("staging failed".into()),false,||{reopened=true;Ok(())});
        assert!(result.is_err());
        assert!(reopened);
    }

    #[test]
    fn transaction_startup_recovery_is_not_repeated_by_the_worker() {
        let result=recover_after_exit::<()>(Err("transaction already recovered".into()),true,||panic!("duplicate recovery"));
        assert!(result.is_err());
    }

    #[test]
    fn parent_handle_is_bound_to_the_actual_executable_path() {
        let path=std::env::current_exe().unwrap().canonicalize().unwrap();
        assert!(ParentProcess::open(std::process::id(),&path).is_ok());
        assert!(ParentProcess::open(std::process::id(),Path::new("C:\\unrelated.exe")).is_err());
    }

    #[test]
    fn arbitrary_paths_are_not_accepted_as_update_tickets() {
        let dir=tempfile::tempdir().unwrap();
        let path=dir.path().join("ticket.json");
        fs::write(&path,b"{}").unwrap();
        assert!(checked_ticket_path(&path).is_err());
    }
}
