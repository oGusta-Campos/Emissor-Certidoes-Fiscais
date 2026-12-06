use std::{fs, path::{Path, PathBuf}};

pub fn replace_and_restart(
    candidate: &Path, target: &Path,
    verify: impl Fn(&Path) -> Result<(), String>,
    mut start: impl FnMut(&Path) -> Result<(), String>,
) -> Result<PathBuf, String> {
    verify(candidate)?;
    let directory=target.parent().ok_or("Pasta do executável inválida.")?;
    let id=uuid::Uuid::new_v4();
    let staging=directory.join(format!(".emissor-update-{id}.exe"));
    let backup=directory.join(format!("EmissorTN-anterior-{id}.exe"));
    // Stage in the destination directory so the final rename stays on one volume.
    let result=(|| {
        fs::copy(candidate,&staging).map_err(|_|"Não foi possível gravar nesta pasta. A versão atual foi mantida.".to_string())?;
        verify(&staging)?;
        fs::rename(target,&backup).map_err(|_|"O executável ainda está em uso ou a pasta não permite atualização. A versão atual foi mantida.".to_string())?;
        if fs::rename(&staging,target).is_err() {
            fs::rename(&backup,target).map_err(|_|format!("Não foi possível restaurar o executável. A versão anterior está em {}.",backup.display()))?;
            return Err("Não foi possível concluir a atualização. A versão anterior foi restaurada.".into());
        }
        if let Err(error)=start(target) {
            // Only the newly installed, verified file is removed here.
            fs::remove_file(target).map_err(|_|format!("Não foi possível reiniciar. A versão anterior está em {}.",backup.display()))?;
            fs::rename(&backup,target).map_err(|_|format!("Não foi possível restaurar. A versão anterior está em {}.",backup.display()))?;
            let _=start(target);
            return Err(format!("A versão anterior foi restaurada: {error}"));
        }
        Ok(backup.clone())
    })();
    if staging.exists() { let _=fs::remove_file(staging); }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn fixture() -> (tempfile::TempDir, PathBuf, PathBuf) {
        let dir = tempfile::tempdir().unwrap();
        let target = dir.path().join("Emissor TN.exe");
        let candidate = dir.path().join("candidate.exe");
        fs::write(&target, b"previous app").unwrap();
        fs::write(&candidate, b"updated app").unwrap();
        (dir,target,candidate)
    }

    #[test]
    fn replaces_in_place_and_keeps_the_previous_executable() {
        let (_dir,target,candidate)=fixture();
        let backup=replace_and_restart(&candidate,&target,|_|Ok(()),|path| {
            assert_eq!(fs::read(path).unwrap(),b"updated app"); Ok(())
        }).unwrap();
        assert_eq!(fs::read(target).unwrap(),b"updated app");
        assert_eq!(fs::read(backup).unwrap(),b"previous app");
    }

    #[test]
    fn restores_and_relaunches_previous_version_if_startup_fails() {
        let (_dir,target,candidate)=fixture();
        let mut attempts=0;
        let result=replace_and_restart(&candidate,&target,|_|Ok(()),|path| {
            attempts+=1;
            if attempts==1 { Err("startup failed".into()) }
            else { assert_eq!(fs::read(path).unwrap(),b"previous app"); Ok(()) }
        });
        assert!(result.is_err());
        assert_eq!(attempts,2);
        assert_eq!(fs::read(target).unwrap(),b"previous app");
    }

    #[test]
    fn never_changes_the_target_when_integrity_check_fails() {
        let (_dir,target,candidate)=fixture();
        let result=replace_and_restart(&candidate,&target,|_|Err("invalid signature".into()),|_|panic!("must not run"));
        assert!(result.is_err());
        assert_eq!(fs::read(target).unwrap(),b"previous app");
    }
}
