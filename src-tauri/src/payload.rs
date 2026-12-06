use std::{io::Cursor, path::Path, process::Command};

const ENGINE_ARCHIVE: &[u8] =
    include_bytes!(concat!(env!("CARGO_MANIFEST_DIR"), "/payload/engine.zip"));
pub const ENGINE_EXE: &str = "EmissorEngine.exe";

pub fn extract(base: &Path) -> Result<tempfile::TempDir, Box<dyn std::error::Error>> {
    std::fs::create_dir_all(base)?;
    let directory = tempfile::Builder::new()
        .prefix("emissor-")
        .tempdir_in(base)?;
    let mut archive = zip::ZipArchive::new(Cursor::new(ENGINE_ARCHIVE))?;
    archive.extract(directory.path())?;
    if !directory.path().join(ENGINE_EXE).is_file() {
        return Err("Executável do motor ausente.".into());
    }
    Ok(directory)
}

pub fn command(directory: &Path, argument: &str) -> Command {
    let mut command = Command::new(directory.join(ENGINE_EXE));
    command
        .arg(argument)
        .current_dir(directory)
        .env_remove("SYNC_HUB_ENGINE_TEST_MODE")
        .env_remove("SYNC_HUB_ENGINE_TEST_BRIDGE_PORT")
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command
}

pub fn check_runtime() -> Result<serde_json::Value, Box<dyn std::error::Error>> {
    let runtime = extract(&std::env::temp_dir())?;
    let execution = command(runtime.path(), "--check-runtime").output()?;
    let report: serde_json::Value = serde_json::from_slice(&execution.stdout)?;
    if !execution.status.success()
        || report["version"] != env!("CARGO_PKG_VERSION")
        || report["protocolVersion"] != 1
        || report["qtLoaded"] != false
    {
        return Err("O motor incluído não corresponde à versão do Emissor TN.".into());
    }
    Ok(report)
}
