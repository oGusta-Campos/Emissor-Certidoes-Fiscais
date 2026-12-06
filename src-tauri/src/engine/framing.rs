use std::io::{self, BufRead, Read};
pub const MAX_FRAME_BYTES: usize = 2 * 1024 * 1024;
pub fn read_frame(reader: &mut impl BufRead) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    reader
        .take((MAX_FRAME_BYTES + 2) as u64)
        .read_until(b'\n', &mut bytes)?;
    if bytes.len() > MAX_FRAME_BYTES + 1
        || (bytes.len() > MAX_FRAME_BYTES && !bytes.ends_with(b"\n"))
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Mensagem do Emissor excedeu o limite.",
        ));
    }
    if !bytes.ends_with(b"\n") {
        return Err(io::Error::new(
            io::ErrorKind::UnexpectedEof,
            "Comunicação do Emissor interrompida.",
        ));
    }
    bytes.pop();
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufReader, Cursor};
    #[test]
    fn retains_separate_frames_and_accepts_utf8() {
        let mut r = BufReader::with_capacity(3, Cursor::new("ação\nsegunda\n".as_bytes()));
        assert_eq!(read_frame(&mut r).unwrap(), "ação".as_bytes());
        assert_eq!(read_frame(&mut r).unwrap(), b"segunda");
    }
    #[test]
    fn rejects_oversized_and_partial_frames() {
        let mut r = Cursor::new(vec![b'a'; MAX_FRAME_BYTES + 1]);
        assert_eq!(
            read_frame(&mut r).unwrap_err().kind(),
            io::ErrorKind::InvalidData
        );
        let mut partial = Cursor::new(b"{unfinished}");
        assert_eq!(
            read_frame(&mut partial).unwrap_err().kind(),
            io::ErrorKind::UnexpectedEof
        );
    }
    #[test]
    fn empty_stream_is_not_a_response() {
        assert!(read_frame(&mut Cursor::new(b"")).is_err());
    }
}
