use std::net::TcpListener;
use std::process::Command;

/// The menu entry runs the client with no arguments. Without --text it only
/// checks the connection: it must not build the real screen backends (on
/// Wayland that opens the screen-share dialog) before it even reaches the
/// brain. With no brain listening, the only error is the connection's.
#[test]
fn a_run_without_text_builds_no_screen_backend() {
    let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
    let out = Command::new(env!("CARGO_BIN_EXE_skyfall-linux"))
        .args(["--brain", &format!("ws://127.0.0.1:{port}/v1/session")])
        .env_remove("DISPLAY")
        .env_remove("WAYLAND_DISPLAY")
        .output()
        .unwrap();
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert_eq!(out.status.code(), Some(1), "{stderr}");
    assert!(stderr.contains("cannot reach the brain"), "{stderr}");
    assert!(!stderr.contains("Skyfall is sharing"), "{stderr}");
}

#[test]
fn help_describes_the_capture_options_without_a_display_or_brain() {
    let out = Command::new(env!("CARGO_BIN_EXE_skyfall-linux"))
        .arg("--help")
        .env_remove("DISPLAY")
        .env_remove("WAYLAND_DISPLAY")
        .output()
        .unwrap();
    let help = String::from_utf8(out.stdout).unwrap();
    assert!(out.status.success() && out.stderr.is_empty());
    assert!(help.contains("usage: skyfall-linux [--fake]"));
    assert!(help.contains("--max-width") && help.contains("--private"));
}

#[test]
fn manage_consent_offline_and_never_clear_it_as_a_side_effect_of_a_task() {
    let home = std::env::temp_dir().join(format!("skyfall-consent-cli-{}", std::process::id()));
    let dir = home.join(".skyfall");
    std::fs::create_dir_all(&dir).unwrap();
    let file = dir.join("client-consent.json");
    let run = |args: &[&str]| {
        Command::new(env!("CARGO_BIN_EXE_skyfall-linux"))
            .args(args)
            .env("HOME", &home)
            .env("USERPROFILE", &home)
            .env_remove("DISPLAY")
            .env_remove("WAYLAND_DISPLAY")
            .output()
            .unwrap()
    };
    std::fs::write(&file, br#"{"accepted":["Google","Anthropic"]}"#).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o600)).unwrap();
    }
    let show = run(&["--show-consent"]);
    assert!(show.status.success() && show.stderr.is_empty());
    assert_eq!(
        String::from_utf8(show.stdout).unwrap().trim(),
        "Saved client recipients:\n  Anthropic\n  Google"
    );
    assert_eq!(run(&["--text", "--forget-consent"]).status.code(), Some(2));
    assert!(file.exists());
    assert!(run(&["--forget-consent"]).status.success());
    assert!(!file.exists());
    assert!(run(&["--forget-consent"]).status.success());
    std::fs::remove_dir_all(&home).unwrap();
}
