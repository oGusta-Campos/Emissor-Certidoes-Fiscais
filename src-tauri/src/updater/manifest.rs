use serde::{Deserialize, Serialize};
use ed25519_dalek::{Signature, VerifyingKey};
use semver::Version;
use sha2::{Digest, Sha256};
use std::{fs::File, io::Read, path::Path};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReleaseManifest {
    pub schema: u32,
    pub version: String,
    pub url: String,
    pub sha256: String,
    pub size: u64,
    pub notes: String,
}

#[derive(Debug, Clone)]
pub struct SignedRelease {
    pub manifest: ReleaseManifest,
    pub document: String,
    pub signature: String,
}

/// Repositório cujas releases o Emissor consulta e de onde baixa o executável.
pub const RELEASE_REPOSITORY: &str = "oGusta-Campos/Emissor-Certidoes-Fiscais";

/// Repositórios aceitos no campo `url` do manifesto assinado. As releases do
/// canal original são espelhadas sem alteração, então o manifesto assinado
/// continua apontando para lá; o download é feito do `RELEASE_REPOSITORY`,
/// e a integridade é garantida pelo SHA-256 e tamanho assinados.
pub const SIGNED_URL_REPOSITORIES: [&str; 2] = [RELEASE_REPOSITORY, "ticartoriomorrinhos-dotcom/EmissorTN"];

pub fn release_asset_url(repository: &str, version: &str) -> String {
    format!("https://github.com/{repository}/releases/download/v{version}/Emissor-TN-{version}-Independente.exe")
}

/// Endereço do executável no repositório de releases configurado.
pub fn download_url(manifest: &ReleaseManifest) -> String {
    release_asset_url(RELEASE_REPOSITORY, &manifest.version)
}

pub const MAX_BINARY_BYTES: u64 = 300 * 1024 * 1024;
pub const MAX_MANIFEST_BYTES: usize = 64 * 1024;

pub fn verify_release(document: &str, signature: &str, current: &str) -> Result<Option<SignedRelease>, String> {
    let public = hex::decode(include_str!("../../update-public-key.hex").trim())
        .map_err(|_| "Chave pública de atualização inválida.")?;
    let key: [u8;32] = public.try_into().map_err(|_| "Chave pública de atualização inválida.")?;
    verify_with_key(document, signature, current, &key)
}

pub fn verify_with_key(document: &str, signature: &str, current: &str, key: &[u8; 32]) -> Result<Option<SignedRelease>, String> {
    if document.len() > MAX_MANIFEST_BYTES || signature.len() > 256 {
        return Err("Os metadados de atualização excederam o limite.".into());
    }
    let bytes = hex::decode(signature.trim()).map_err(|_| "Assinatura de atualização inválida.")?;
    let signature_bytes = Signature::from_slice(&bytes).map_err(|_| "Assinatura de atualização inválida.")?;
    VerifyingKey::from_bytes(key).map_err(|_| "Chave pública de atualização inválida.")?
        .verify_strict(document.as_bytes(), &signature_bytes)
        .map_err(|_| "Não foi possível confirmar a origem desta atualização.")?;
    let manifest: ReleaseManifest = serde_json::from_str(document).map_err(|_| "Manifesto de atualização inválido.")?;
    let version = Version::parse(&manifest.version).map_err(|_| "Versão de atualização inválida.")?;
    let current = Version::parse(current).map_err(|_| "Versão atual inválida.")?;
    let url_allowed = SIGNED_URL_REPOSITORIES.iter()
        .any(|repository| manifest.url == release_asset_url(repository, &manifest.version));
    if manifest.schema != 1 || !version.pre.is_empty() || !version.build.is_empty()
        || version.to_string() != manifest.version || !url_allowed
        || manifest.size == 0 || manifest.size > MAX_BINARY_BYTES
        || manifest.sha256.len() != 64 || hex::decode(&manifest.sha256).is_err()
        || manifest.notes.len() > 16 * 1024 {
        return Err("Os dados desta atualização não são compatíveis com o Emissor.".into());
    }
    if version <= current { return Ok(None); }
    Ok(Some(SignedRelease { manifest, document: document.into(), signature: signature.trim().into() }))
}

pub fn verify_file(path: &Path, release: &ReleaseManifest) -> Result<(), String> {
    let mut file = File::open(path).map_err(|_| "Não foi possível ler a atualização baixada.")?;
    if file.metadata().map_err(|_| "Não foi possível conferir a atualização.")?.len() != release.size {
        return Err("O tamanho da atualização não confere. O arquivo não será executado.".into());
    }
    let mut digest = Sha256::new();
    let mut total = 0u64;
    let mut buffer = [0u8; 64 * 1024];
    loop {
        let size = file.read(&mut buffer).map_err(|_| "Não foi possível conferir a atualização.")?;
        if size == 0 { break; }
        total += size as u64;
        if total > release.size { return Err("O tamanho da atualização não confere.".into()); }
        digest.update(&buffer[..size]);
    }
    if total != release.size || !hex::encode(digest.finalize()).eq_ignore_ascii_case(&release.sha256) {
        return Err("A integridade da atualização não confere. O arquivo não será executado.".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signer, SigningKey};
    use sha2::{Digest, Sha256};

    fn fixture(version: &str) -> (ReleaseManifest, SigningKey) {
        (ReleaseManifest {
            schema: 1, version: version.into(),
            url: release_asset_url("ticartoriomorrinhos-dotcom/EmissorTN", version),
            sha256: hex::encode(Sha256::digest(b"new application")),
            size: 15, notes: "Atualização assinada".into(),
        }, SigningKey::from_bytes(&[7u8; 32]))
    }

    fn verified(release: &ReleaseManifest, key: &SigningKey, current: &str) -> Result<Option<SignedRelease>, String> {
        let data = serde_json::to_string(release).unwrap();
        verify_with_key(&data, &hex::encode(key.sign(data.as_bytes()).to_bytes()), current, &key.verifying_key().to_bytes())
    }

    #[test]
    fn accepts_authentic_stable_upgrade_and_ignores_equal_or_older_versions() {
        let (release, key) = fixture("0.2.174");
        assert_eq!(verified(&release, &key, "0.2.173").unwrap().unwrap().manifest.version, "0.2.174");
        assert!(verified(&release, &key, "0.2.174").unwrap().is_none());
        assert!(verified(&release, &key, "0.2.175").unwrap().is_none());
    }

    #[test]
    fn accepts_manifests_signed_for_the_original_or_the_mirror_repository_and_downloads_from_the_mirror() {
        for repository in SIGNED_URL_REPOSITORIES {
            let (mut release, key) = fixture("0.2.180");
            release.url = release_asset_url(repository, "0.2.180");
            let accepted = verified(&release, &key, "0.2.179").unwrap().unwrap();
            assert_eq!(download_url(&accepted.manifest),
                "https://github.com/oGusta-Campos/Emissor-Certidoes-Fiscais/releases/download/v0.2.180/Emissor-TN-0.2.180-Independente.exe");
        }
    }

    #[test]
    fn rejects_modified_manifest_and_wrong_signer() {
        let (release, key) = fixture("0.2.174");
        let data = serde_json::to_string(&release).unwrap();
        let signature = hex::encode(key.sign(data.as_bytes()).to_bytes());
        assert!(verify_with_key(&data.replace("0.2.174", "0.2.999"), &signature, "0.2.173", &key.verifying_key().to_bytes()).is_err());
        assert!(verify_with_key(&data, &signature, "0.2.173", &SigningKey::from_bytes(&[9u8;32]).verifying_key().to_bytes()).is_err());
        assert!(verify_with_key(&data, "not-a-signature", "0.2.173", &key.verifying_key().to_bytes()).is_err());
    }

    #[test]
    fn rejects_external_urls_prereleases_oversize_and_invalid_hashes_even_when_signed() {
        let (release, key) = fixture("0.2.174");
        let mut invalid = Vec::new();
        for url in ["http://github.com/bad", "https://evil.example/app.exe", "https://github.com/other/repo/releases/download/v0.2.174/app.exe"] {
            let mut item = release.clone(); item.url = url.into(); invalid.push(item);
        }
        let mut item = release.clone(); item.version = "0.2.175-beta.1".into(); invalid.push(item);
        let mut item = release.clone(); item.size = MAX_BINARY_BYTES + 1; invalid.push(item);
        let mut item = release.clone(); item.size = 0; invalid.push(item);
        let mut item = release.clone(); item.sha256 = "x".repeat(64); invalid.push(item);
        let mut item = release.clone(); item.schema = 2; invalid.push(item);
        for item in invalid { assert!(verified(&item, &key, "0.2.173").is_err(), "{:?}", item); }
    }

    #[test]
    fn checks_download_size_and_hash_before_a_file_can_be_applied() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("candidate.exe");
        let (release, _) = fixture("0.2.174");
        std::fs::write(&path, b"new application").unwrap();
        assert!(verify_file(&path, &release).is_ok());
        std::fs::write(&path, b"bad application").unwrap();
        assert!(verify_file(&path, &release).is_err());
        std::fs::write(&path, b"short").unwrap();
        assert!(verify_file(&path, &release).is_err());
    }
}
