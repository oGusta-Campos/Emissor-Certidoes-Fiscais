use crate::api_error::ApiError;
use serde_json::Value;

/// Complete the existing setup response in the native host. Browser clipboard
/// permissions/focus do not apply when Chrome has already taken the foreground.
pub(super) fn complete_setup(
    mut response: Value,
    mut write: impl FnMut(&str) -> Result<(), ()>,
) -> Result<Value, ApiError> {
    let path = response
        .get("extensionDir")
        .and_then(Value::as_str)
        .filter(|path| !path.trim().is_empty() && !path.contains('\0') && path.len() <= 32768)
        .ok_or_else(|| {
            ApiError::invalid_request(
                "O Emissor não retornou o caminho da extensão. Tente configurar novamente.",
            )
        })?;
    // Another Windows application may briefly hold the clipboard open.
    for attempt in 0..4 {
        if write(path).is_ok() {
            response["clipboardCopied"] = Value::Bool(true);
            return Ok(response);
        }
        if attempt < 3 {
            std::thread::sleep(std::time::Duration::from_millis(25));
        }
    }
    Err(ApiError::invalid_request("O Chrome foi aberto, mas não foi possível copiar o caminho da extensão. Escolha Configurar extensão novamente."))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn copies_the_exact_unicode_directory_without_quotes() {
        let path = r"C:\Users\João Silva\Extensão do Emissor";
        let mut copied = String::new();
        let response = complete_setup(
            json!({"extensionDir": path, "chromeOpened": true}),
            |value| {
                copied = value.to_owned();
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(copied, path);
        assert_eq!(response["clipboardCopied"], true);
        assert_eq!(response["chromeOpened"], true);
    }
    #[test]
    fn retries_a_temporarily_busy_clipboard() {
        let mut attempts = 0;
        assert!(
            complete_setup(json!({"extensionDir": "C:/Emissor/extension"}), |_| {
                attempts += 1;
                if attempts < 3 {
                    Err(())
                } else {
                    Ok(())
                }
            })
            .is_ok()
        );
        assert_eq!(attempts, 3);
    }
    #[test]
    fn does_not_claim_success_if_copying_fails() {
        let mut attempts = 0;
        let error = complete_setup(json!({"extensionDir": "C:/Emissor/extension"}), |_| {
            attempts += 1;
            Err(())
        })
        .unwrap_err();
        assert_eq!(attempts, 4);
        assert!(error.message.contains("não foi possível copiar"));
    }
    #[test]
    fn rejects_invalid_setup_responses_without_touching_clipboard() {
        for response in [
            json!({}),
            json!({"extensionDir": ""}),
            json!({"extensionDir": "a\u{0000}b"}),
        ] {
            assert!(
                complete_setup(response, |_| panic!("must not write invalid setup data")).is_err()
            );
        }
    }
}
