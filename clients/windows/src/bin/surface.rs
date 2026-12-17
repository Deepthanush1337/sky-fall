//! Child of the Qt client. Anonymous pipes only, no network listener.
//! Never grants Drive. The only live backend here is target-bound Background.
//! Commands and AX messages use the same v1 parser and guards as the CLI.
#[cfg(not(windows))]
fn main() {
    eprintln!("Windows Graphics Capture requires Windows.");
    std::process::exit(1);
}

#[cfg(windows)]
fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

#[cfg(windows)]
fn run() -> Result<(), String> {
    use skyfall_client_core::{
        privacy::{CaptureScope, TargetBinding},
        protocol::Mode,
        session::{Client, ClientConfig},
        transport::{Incoming, Transport, mem_pair},
    };
    use skyfall_windows::{CLIENT_NAME, win};
    use std::io::{self, BufRead, Write};
    use std::time::Duration;

    win::init()?;
    let mut values = std::env::args().skip(1);
    let mode = values.next().ok_or("missing operation")?;
    if mode == "list" {
        let mut seen = std::collections::BTreeSet::new();
        for (_, w) in win::probe::windows() {
            if w.on_screen
                && seen.insert(w.owner.pid)
                && let Some(image) = win::probe::image_path(w.owner.pid)
                && let Some(name) = std::path::Path::new(&image).file_name().and_then(|v| v.to_str())
                && !name.contains(['\n', '\t', '\r'])
            {
                println!("{}\t{}\t{}", w.owner.pid, w.owner.start_time, name);
            }
        }
        return Ok(());
    }
    let mut cfg = ClientConfig::new(CLIENT_NAME);
    let mut bounds = [0.; 4];
    for field in &mut bounds {
        *field = values
            .next()
            .ok_or("missing bounds")?
            .parse::<f64>()
            .map_err(|_| "bad bounds")?;
    }
    let target = if let Some(pid) = values.next() {
        let t = TargetBinding {
            pid: pid.parse().map_err(|_| "bad pid")?,
            start_time: values
                .next()
                .ok_or("missing process identity")?
                .parse()
                .map_err(|_| "bad identity")?,
        };
        if win::probe::start_time(t.pid) != Some(t.start_time) {
            return Err("app closed or restarted".into());
        }
        Some(t)
    } else {
        None
    };
    cfg.mode = match mode.as_str() {
        "preview" | "protected-screen" => Mode::DryRun,
        "background" if target.is_some() => Mode::Background,
        _ => return Err("unsupported mode or missing app".into()),
    };
    let b = win::backends(target, cfg.mode == Mode::Background)?;
    let display = b
        .capture
        .displays()
        .iter()
        .map(|d| d.id)
        .find(|&id| b.capture.display_bounds(id) == Some(bounds))
        .ok_or("display changed")?;
    cfg.scope = match target {
        Some(binding) => CaptureScope::Private {
            display,
            binding,
            name: win::probe::image_path(binding.pid).ok_or("app changed")?,
        },
        None => CaptureScope::FullScreen { display },
    };
    let (transport, mut pipe) = mem_pair();
    let mut client = Client::new(cfg, transport, b);
    let stdout = io::stdout();
    let mut out = stdout.lock();
    for request in io::stdin().lock().lines() {
        let msg = request.map_err(|_| "pipe closed")?;
        if msg == "capture" {
            if !client.capture_once()? {
                return Err("No shareable window on the selected display.".into());
            }
        } else {
            if msg.len() > 256 * 1024 {
                return Err("oversized event".into());
            }
            pipe.send_text(msg)?;
            client.pump(Duration::ZERO)?;
        }
        let io_error = |_: io::Error| "client disconnected";
        while let Some(reply) = pipe.recv(Duration::ZERO)? {
            let (kind, bytes) = match reply {
                Incoming::Text(text) => (1, text.into_bytes()),
                Incoming::Binary(bytes) => (2, bytes),
                Incoming::Closed => break,
            };
            out.write_all(&[kind]).map_err(io_error)?;
            out.write_all(&(bytes.len() as u32).to_be_bytes()).map_err(io_error)?;
            out.write_all(&bytes).map_err(io_error)?;
        }
        out.write_all(&[0]).map_err(io_error)?;
        out.flush().map_err(io_error)?;
    }
    Ok(())
}
