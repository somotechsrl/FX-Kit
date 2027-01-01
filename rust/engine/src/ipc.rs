//! One-line messages on the local sockets between the FX-Kit processes.
use anyhow::{Context, Result, ensure};
#[cfg(unix)]
pub use std::os::unix::net::{UnixListener, UnixStream};
use std::{
    io::{ErrorKind, Read, Write},
    time::{Duration, Instant},
};
#[cfg(windows)]
pub use uds_windows::{UnixListener, UnixStream};

/// Reads one message, without its final newline, of at most `limit` bytes.
///
/// It polls and stops at the newline. On Windows a blocking read may miss the
/// arrival of the data, or the close of the other side, and wait for its whole
/// timeout; and an accepted socket does not block when its listener does not.
pub fn read_line(stream: &mut UnixStream, limit: usize, timeout: Duration) -> Result<Vec<u8>> {
    stream.set_nonblocking(true)?;
    let end = Instant::now() + timeout;
    let mut line = Vec::new();
    let mut bytes = [0u8; 4096];
    loop {
        match stream.read(&mut bytes) {
            Ok(0) => anyhow::bail!("Messaggio incompleto"),
            Ok(count) => {
                line.extend_from_slice(&bytes[..count]);
                if line.ends_with(b"\n") {
                    line.pop();
                    ensure!(line.len() <= limit, "Messaggio troppo lungo");
                    return Ok(line);
                }
                ensure!(line.len() <= limit, "Messaggio troppo lungo");
            }
            Err(error) if error.kind() == ErrorKind::Interrupted => {}
            Err(error) if error.kind() == ErrorKind::WouldBlock => {
                ensure!(Instant::now() < end, "Tempo di risposta scaduto");
                std::thread::sleep(Duration::from_millis(1));
            }
            Err(error) => return Err(error.into()),
        }
    }
}

/// Sends one message; `line` must not hold newlines, as JSON never does.
pub fn write_line(stream: &mut UnixStream, mut line: Vec<u8>, timeout: Duration) -> Result<()> {
    line.push(b'\n');
    stream.set_nonblocking(false)?;
    stream.set_write_timeout(Some(timeout))?;
    stream.write_all(&line).context("Messaggio non inviato")
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    };

    /// The listener does not block and the server closes right after its
    /// answer: on Windows about one answer in 600 was lost.
    #[test]
    fn every_request_is_answered() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("t.sock");
        let listener = UnixListener::bind(&path).unwrap();
        listener.set_nonblocking(true).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let done = stop.clone();
        let limit = Duration::from_secs(5);
        let server = std::thread::spawn(move || {
            while !done.load(Ordering::Acquire) {
                match listener.accept() {
                    Ok((mut stream, _)) => {
                        let line = read_line(&mut stream, 100_000, limit).unwrap();
                        write_line(&mut stream, line, limit).unwrap();
                    }
                    Err(_) => std::thread::sleep(Duration::from_micros(500)),
                }
            }
        });
        let end = Instant::now() + Duration::from_secs(15);
        for n in 0..4000usize {
            // Sometimes the server accepts before the request leaves.
            let size = if n % 50 == 0 { 60_000 } else { 80 };
            let mut stream = UnixStream::connect(&path).unwrap();
            if n % 7 == 0 {
                std::thread::sleep(Duration::from_millis(1));
            }
            write_line(&mut stream, vec![b'a'; size], limit).unwrap();
            assert_eq!(read_line(&mut stream, 100_000, limit).unwrap().len(), size);
            if Instant::now() > end {
                break;
            }
        }
        stop.store(true, Ordering::Release);
        server.join().unwrap();
    }

    #[test]
    fn long_and_unfinished_messages_are_refused() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("t.sock");
        let listener = UnixListener::bind(&path).unwrap();
        let limit = Duration::from_secs(5);
        let mut client = UnixStream::connect(&path).unwrap();
        let (mut server, _) = listener.accept().unwrap();
        write_line(&mut client, vec![b'a'; 20], limit).unwrap();
        assert!(read_line(&mut server, 10, limit).is_err());
        assert!(read_line(&mut server, 10, Duration::from_millis(30)).is_err());
        client.write_all(b"half").unwrap();
        drop(client);
        assert!(read_line(&mut server, 10, limit).is_err());
    }
}
