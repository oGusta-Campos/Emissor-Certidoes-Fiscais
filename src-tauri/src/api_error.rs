#[derive(Debug, Clone, serde::Serialize)]
pub struct ApiError {
    pub code: String,
    pub message: String,
}

impl ApiError {
    pub fn new(code: &str, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }

    pub fn new_conflict(message: &str) -> Self {
        Self::new("conflict", message)
    }

    pub fn invalid_request(message: &str) -> Self {
        Self::new("invalid_request", message)
    }

    pub fn internal() -> Self {
        Self::new("internal_error", "Não foi possível concluir a operação.")
    }
}
