use crate::api_error::ApiError;
use serde_json::Value;
#[derive(Debug)]
pub enum Packet {
    Ready(String),
    Response(String, Result<Value, ApiError>),
    Event(String, Value),
    Fatal(ApiError),
}
fn text(value: &Value, max: usize) -> Result<String, ()> {
    let s = value.as_str().ok_or(())?;
    if s.is_empty() || s.len() > max || s.chars().any(char::is_control) {
        return Err(());
    }
    Ok(s.to_owned())
}
fn failure(value: &Value) -> Result<ApiError, ()> {
    let code = text(&value["code"], 64)?;
    if !code.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
        return Err(());
    }
    let message = value["message"].as_str().ok_or(())?;
    if message.trim().is_empty() || message.len() > 2048 {
        return Err(());
    }
    Ok(ApiError {
        code,
        message: message
            .chars()
            .map(|c| if c.is_control() { ' ' } else { c })
            .collect(),
    })
}
pub fn decode(bytes: &[u8]) -> Result<Packet, ()> {
    let value: Value = serde_json::from_slice(bytes).map_err(|_| ())?;
    if value["protocolVersion"].as_u64() != Some(1) {
        return Err(());
    }
    match value["type"].as_str().ok_or(())? {
        "ready" => Ok(Packet::Ready(text(&value["version"], 64)?)),
        "response" => {
            let id = text(&value["requestId"], 128)?;
            let result = if value["ok"].as_bool().ok_or(())? {
                Ok(value.get("data").ok_or(())?.clone())
            } else {
                Err(failure(&value["error"])?)
            };
            Ok(Packet::Response(id, result))
        }
        "event" => {
            let event = text(&value["event"], 64)?;
            if !event
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'_')
            {
                return Err(());
            }
            Ok(Packet::Event(event, value.get("data").ok_or(())?.clone()))
        }
        "error" | "fatal" => Ok(Packet::Fatal(failure(&value["error"])?)),
        _ => Err(()),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn correlates_out_of_order_responses_without_using_event_order() {
        for id in ["second", "first"] {
            let message = serde_json::json!({"protocolVersion":1,"type":"response","requestId":id,"ok":true,"data":{"found":id}});
            match decode(&serde_json::to_vec(&message).unwrap()).unwrap() {
                Packet::Response(response, Ok(data)) => {
                    assert_eq!(response, id);
                    assert_eq!(data["found"], id);
                }
                _ => panic!("unexpected packet"),
            }
        }
    }
    #[test]
    fn accepts_versioned_ready_and_events() {
        assert!(
            matches!(decode(br#"{"protocolVersion":1,"type":"ready","version":"0.2.172"}"#),Ok(Packet::Ready(v)) if v=="0.2.172")
        );
        assert!(
            matches!(decode(br#"{"protocolVersion":1,"type":"event","event":"operation.updated","data":{"state":"running"}}"#),Ok(Packet::Event(name,_)) if name=="operation.updated")
        );
    }
    #[test]
    fn rejects_unknown_protocol_truncated_response_and_oversized_error() {
        for bytes in [
            br#"{"protocolVersion":2,"type":"ready","version":"0.2.172"}"#.as_slice(),
            br#"{"protocolVersion":1,"type":"response","ok":true}"#.as_slice(),
            br#"{"protocolVersion":1,"type":"unrecognized"}"#.as_slice(),
        ] {
            assert!(decode(bytes).is_err());
        }
        let bytes=serde_json::to_vec(&serde_json::json!({"protocolVersion":1,"type":"error","error":{"code":"FAIL","message":"x".repeat(4096)}})).unwrap();
        assert!(decode(&bytes).is_err());
    }
    #[test]
    fn preserves_domain_error_category_and_no_success_data() {
        let packet=decode(br#"{"protocolVersion":1,"type":"response","requestId":"1","ok":false,"error":{"code":"RECONCILIATION_REQUIRED","message":"Confira o GED."}}"#).unwrap();
        assert!(matches!(packet,Packet::Response(_,Err(e)) if e.code=="RECONCILIATION_REQUIRED"));
    }
}

#[cfg(test)]
mod additional_tests {
    use super::*;
    #[test]
    fn a_multiline_validation_error_does_not_break_engine_transport() {
        let packet=decode(br#"{"protocolVersion":1,"type":"response","requestId":"x","ok":false,"error":{"code":"VALIDATION_ERROR","message":"Primeira linha\nSegunda linha"}}"#).unwrap();
        assert!(
            matches!(packet,Packet::Response(_,Err(e)) if e.message=="Primeira linha Segunda linha")
        );
    }
}
