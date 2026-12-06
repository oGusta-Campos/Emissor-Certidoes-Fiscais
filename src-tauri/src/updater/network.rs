use super::manifest::{self, SignedRelease};
use reqwest::{blocking::{Client, Response}, redirect::Policy, StatusCode};
use std::{fs::OpenOptions, io::{Read, Write}, path::Path, time::Duration};
use url::Url;

const MANIFEST_URL: &str = "https://github.com/oGusta-Campos/Emissor-Certidoes-Fiscais/releases/latest/download/latest.json";

pub fn read_limited(reader: impl Read, limit: u64) -> Result<Vec<u8>, String> {
    let mut bytes = Vec::new();
    reader.take(limit + 1).read_to_end(&mut bytes).map_err(|_| "Não foi possível ler os dados da atualização.")?;
    if bytes.len() as u64 > limit { return Err("A resposta da atualização excedeu o limite.".into()); }
    Ok(bytes)
}

pub fn allowed_redirect(url: &Url) -> bool {
    url.scheme() == "https" && url.port_or_known_default() == Some(443)
        && url.username().is_empty() && url.password().is_none()
        && matches!(url.host_str(), Some("github.com" | "release-assets.githubusercontent.com" | "objects.githubusercontent.com"))
}

fn client(timeout: u64) -> Result<Client, String> {
    Client::builder().https_only(true).connect_timeout(Duration::from_secs(8))
        .timeout(Duration::from_secs(timeout)).user_agent(concat!("EmissorTN/", env!("CARGO_PKG_VERSION")))
        .redirect(Policy::custom(|attempt| {
            if attempt.previous().len() >= 5 || !allowed_redirect(attempt.url()) {
                attempt.error("Redirecionamento de atualização não permitido")
            } else { attempt.follow() }
        })).build().map_err(|_| "Não foi possível preparar a conexão de atualização.".into())
}

fn fetch(client: &Client, url: &str) -> Result<Response, String> {
    client.get(url).header("Cache-Control", "no-cache").send()
        .map_err(|_| "Não foi possível consultar o GitHub. Confira a conexão e tente novamente.".into())
}

pub fn check(current: &str) -> Result<Option<SignedRelease>, String> {
    let client = client(10)?;
    let response = fetch(&client, MANIFEST_URL)?;
    if response.status() == StatusCode::NOT_FOUND { return Ok(None); }
    if !response.status().is_success() { return Err("O canal de atualizações está indisponível no momento.".into()); }
    let document = String::from_utf8(read_limited(response, manifest::MAX_MANIFEST_BYTES as u64)?)
        .map_err(|_| "Os dados da atualização não são válidos.".to_string())?;
    let response = fetch(&client, &format!("{MANIFEST_URL}.sig"))?;
    if !response.status().is_success() { return Err("A assinatura da atualização não está disponível.".into()); }
    let signature = String::from_utf8(read_limited(response, 256)?).map_err(|_| "A assinatura da atualização não é válida.".to_string())?;
    manifest::verify_release(&document, &signature, current)
}

pub fn download(release: &SignedRelease, destination: &Path) -> Result<(), String> {
    let client = client(180)?;
    let mut response = fetch(&client, &manifest::download_url(&release.manifest))?;
    if !response.status().is_success() { return Err("Não foi possível baixar esta atualização.".into()); }
    if response.content_length().is_some_and(|length| length != release.manifest.size) {
        return Err("O tamanho informado pelo servidor não corresponde à atualização.".into());
    }
    let mut file = OpenOptions::new().create_new(true).write(true).open(destination)
        .map_err(|_| "Não foi possível salvar a atualização. Confira o espaço e as permissões da pasta.".to_string())?;
    let mut total = 0u64;
    let mut buffer = [0u8; 64 * 1024];
    loop {
        let count = response.read(&mut buffer).map_err(|_| "O download foi interrompido. Tente novamente.".to_string())?;
        if count == 0 { break; }
        total += count as u64;
        if total > release.manifest.size { return Err("O arquivo recebido excedeu o tamanho da atualização.".into()); }
        file.write_all(&buffer[..count]).map_err(|_| "Não foi possível salvar a atualização.".to_string())?;
    }
    file.sync_all().map_err(|_| "Não foi possível concluir a gravação da atualização.".to_string())?;
    drop(file);
    manifest::verify_file(destination, &release.manifest)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn accepts_bounded_responses_and_rejects_unbounded_payloads() {
        assert_eq!(read_limited(Cursor::new(b"signed"), 6).unwrap(), b"signed");
        assert!(read_limited(Cursor::new(b"oversize"), 6).is_err());
    }

    #[test]
    fn manifest_comes_from_the_configured_release_repository() {
        assert_eq!(MANIFEST_URL, format!("https://github.com/{}/releases/latest/download/latest.json", manifest::RELEASE_REPOSITORY));
    }

    #[test]
    fn follows_only_https_github_asset_hosts() {
        for value in ["https://github.com/a", "https://release-assets.githubusercontent.com/a", "https://objects.githubusercontent.com/a"] {
            assert!(allowed_redirect(&Url::parse(value).unwrap()));
        }
        for value in ["http://github.com/a", "https://github.com.evil.example/a", "https://github.com:444/a", "https://user:secret@github.com/a", "https://evil.example/a"] {
            assert!(!allowed_redirect(&Url::parse(value).unwrap()));
        }
    }
}
