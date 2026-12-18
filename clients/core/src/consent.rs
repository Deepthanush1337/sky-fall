//! Consent before the first frame of a real run, as the Mac app's disclosure
//! screen (`Disclosure.Consent`): the user sees who receives the screen, text
//! and audio, and says yes before anything is captured. The answer is kept
//! per set of recipients in `~/.skyfall/client-consent.json`: a run whose
//! recipients were all accepted before goes ahead, a new one (another model,
//! a hosted safety check) asks again. Everything staying on this computer
//! still needs the first yes.
//!
//! `--fake` runs send the fixture frame, never this computer's screen, and do
//! not ask.

use std::collections::BTreeSet;
use std::io::{self, BufRead, IsTerminal, Read, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// The file the accepted recipients live in, under `~/.skyfall`.
pub const FILE: &str = "client-consent.json";

/// Shows the question and reads the answer; None when no one can answer.
pub type Ask = Box<dyn FnMut(&str) -> Option<String>>;

/// Names the recipients and asks for a yes, once per recipient set.
pub struct Gate {
    /// Where the accepted set is kept. None: nothing is remembered (no home).
    path: Option<PathBuf>,
    /// `--yes`: the user accepted on the command line.
    yes: bool,
    /// Shows the question and reads the answer. None: no one can answer
    /// (no terminal, end of input).
    ask: Ask,
    /// What is shared and how to stop, printed once the user said yes.
    sharing: Option<String>,
}

#[derive(Serialize, Deserialize, Default)]
struct Stored {
    accepted: BTreeSet<String>,
}

impl Gate {
    pub fn new(path: Option<PathBuf>, yes: bool, ask: Ask) -> Self {
        Gate {
            path,
            yes,
            ask,
            sharing: None,
        }
    }

    /// Print `line` (what is shared, how to stop) after the yes, not before
    /// the question.
    pub fn sharing(mut self, line: String) -> Self {
        self.sharing = Some(line);
        self
    }

    /// The gate of a real run in a terminal: `~/.skyfall/client-consent.json`,
    /// the question on stderr and the answer from stdin.
    pub fn terminal(yes: bool) -> Self {
        Gate::new(default_path(), yes, Box::new(ask_terminal))
    }

    /// Ignore earlier approvals and never write this run's decision to disk.
    pub fn once(mut self) -> Self {
        self.path = None;
        self
    }

    /// The recipients accepted so far; None before the first yes.
    fn accepted(&self) -> Option<BTreeSet<String>> {
        load(self.path.as_ref()?).ok().map(|s| s.accepted)
    }

    fn remember(&self, accepted: BTreeSet<String>) -> Result<(), String> {
        let Some(path) = &self.path else { return Ok(()) };
        if let Some(dir) = path.parent() {
            create_private_dir(dir).map_err(|e| format!("cannot keep the consent in {}: {e}", dir.display()))?;
        }
        let text = serde_json::to_string_pretty(&Stored { accepted }).expect("a set of strings serializes");
        save(path, text.as_bytes()).map_err(|e| format!("cannot keep the consent in {}: {e}", path.display()))
    }

    /// Ok once the user accepted every name in `recipients` (now or on an
    /// earlier run); an error, and no frame, otherwise. `output` gets the
    /// line that says which way it went.
    pub fn check(&mut self, recipients: &[String], output: &mut dyn FnMut(String)) -> Result<(), String> {
        // Never ask for (or reuse) approval of a misleadingly rendered name.
        if recipients
            .iter()
            .any(|name| name.trim().is_empty() || name.contains(crate::terminal::changes_layout))
        {
            return Err("no screen sent: invalid service name in the disclosure".into());
        }
        let before = self.accepted();
        let new: Vec<&String> = recipients
            .iter()
            .filter(|r| !before.as_ref().is_some_and(|a| a.contains(*r)))
            .collect();
        if before.is_some() && new.is_empty() {
            output("consent: accepted on an earlier run for these recipients".into());
            output_sharing(&self.sharing, output);
            return Ok(());
        }
        let whom = if recipients.is_empty() {
            "the brain on this computer; it names no hosted service".to_string()
        } else {
            recipients.join(", ")
        };
        if self.yes {
            output(format!("consent: accepted with --yes for {whom}"));
        } else {
            let changed = if before.is_some() {
                let names: Vec<&str> = new.iter().map(|s| s.as_str()).collect();
                format!(
                    " The recipients changed since you last accepted: {} is new.",
                    names.join(", ")
                )
            } else {
                String::new()
            };
            let question = format!(
                "Skyfall sends your screen, the text you type and the text of the app you use to {whom}, \
                 while this run lasts.{changed} No screen is sent before you accept. \
                 Press Enter to accept, or type n and Enter to stop: "
            );
            let answer = (self.ask)(&question);
            let yes = answer.as_deref().is_some_and(|a| {
                let a = a.trim().to_ascii_lowercase();
                a.is_empty() || a == "y" || a == "yes"
            });
            if !yes {
                return Err(match answer {
                    None => "no screen sent: Skyfall needs your yes before the first frame, and no one could \
                             answer (no terminal). Run it in a terminal, or add --yes to accept the recipients \
                             it names."
                        .into(),
                    Some(_) => "no screen sent: you did not accept".into(),
                });
            }
            output(format!("consent: accepted for {whom}"));
        }
        let mut accepted = before.unwrap_or_default();
        accepted.extend(recipients.iter().cloned());
        self.remember(accepted)?;
        output_sharing(&self.sharing, output);
        Ok(())
    }
}

fn output_sharing(sharing: &Option<String>, output: &mut dyn FnMut(String)) {
    if let Some(line) = sharing {
        output(line.clone());
    }
}

/// `~/.skyfall/client-consent.json`: the user's home, USERPROFILE first on
/// Windows (a HOME set by Git Bash or MSYS may point elsewhere), HOME first
/// everywhere else.
pub fn default_path() -> Option<PathBuf> {
    let order = if cfg!(windows) {
        ["USERPROFILE", "HOME"]
    } else {
        ["HOME", "USERPROFILE"]
    };
    let home = order
        .iter()
        .find_map(|name| std::env::var_os(name).filter(|h| !h.is_empty()))?;
    Some(Path::new(&home).join(".skyfall").join(FILE))
}

// Consent records are small sets of recipient names. A broken or unexpectedly
// large file must never authorize a screen share or block on a special file.
const MAX_BYTES: usize = 1024 * 1024;

fn check_file(path: &Path) -> io::Result<()> {
    let meta = std::fs::symlink_metadata(path)?;
    if !meta.is_file() {
        return Err(io::Error::other("expected a regular consent file"));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if meta.nlink() != 1 {
            return Err(io::Error::other("consent file is linked"));
        }
    }
    Ok(())
}

fn load(path: &Path) -> io::Result<Stored> {
    check_file(path)?;
    #[cfg(unix)]
    let file = {
        use rustix::fs::{Mode, OFlags, open};
        use std::os::unix::fs::MetadataExt;
        let flags = OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK;
        let file = std::fs::File::from(open(path, flags, Mode::empty())?);
        let meta = file.metadata()?;
        if !meta.is_file()
            || meta.nlink() != 1
            || meta.uid() != rustix::process::geteuid().as_raw()
            || meta.mode() & 0o022 != 0
        {
            return Err(io::Error::other("expected a private consent file owned by this user"));
        }
        file
    };
    #[cfg(not(unix))]
    let file = std::fs::File::open(path)?;
    let mut data = Vec::new();
    file.take(MAX_BYTES as u64 + 1).read_to_end(&mut data)?;
    if data.len() > MAX_BYTES {
        return Err(io::Error::other("consent file is too large"));
    }
    serde_json::from_slice(&data).map_err(|_| io::Error::other("invalid consent file"))
}

/// Write privately next to the original so an interrupted save cannot truncate
/// the previous decision. Never open the destination for writing through a link.
fn save(path: &Path, data: &[u8]) -> io::Result<()> {
    if data.len() > MAX_BYTES {
        return Err(io::Error::other("consent file is too large"));
    }
    if let Err(e) = check_file(path)
        && e.kind() != io::ErrorKind::NotFound
    {
        return Err(e);
    }
    let id = getrandom::u64().map_err(|_| io::Error::other("cannot create temporary file name"))?;
    let temp = path.with_file_name(format!(".{FILE}.{id:016x}.tmp"));
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&temp)?;
    let written = file.write_all(data).and_then(|_| file.sync_all());
    drop(file);
    let result = written.and_then(|_| std::fs::rename(&temp, path));
    if result.is_err() {
        let _ = std::fs::remove_file(&temp);
    }
    result
}

/// Local-only commands. Never start the brain, request a display or open a
/// saved path for writing. Forgetting also works on a corrupt regular file.
pub(crate) fn manage(path: &Path, forget: bool) -> io::Result<String> {
    let none = "No saved client consent.";
    if forget {
        match check_file(path).and_then(|()| std::fs::remove_file(path)) {
            Ok(()) => Ok("Saved client consent cleared. The next real task will ask again.".into()),
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(none.into()),
            Err(e) => Err(e),
        }
    } else {
        match load(path) {
            Ok(stored) if stored.accepted.is_empty() => Ok("Saved client consent: local only.".into()),
            Ok(stored) => {
                let names = stored
                    .accepted
                    .into_iter()
                    .map(crate::terminal::line)
                    .collect::<Vec<_>>();
                Ok(format!("Saved client recipients:\n  {}", names.join("\n  ")))
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(none.into()),
            Err(e) => Err(e),
        }
    }
}

fn create_private_dir(dir: &Path) -> std::io::Result<()> {
    if dir.is_dir() {
        return Ok(());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(dir)
    }
    #[cfg(not(unix))]
    {
        std::fs::create_dir_all(dir)
    }
}

/// The question on stderr, the answer from stdin; None when stdin is not a
/// terminal (a menu entry, a pipe) or at end of input.
fn ask_terminal(question: &str) -> Option<String> {
    let stdin = std::io::stdin();
    if !stdin.is_terminal() {
        return None;
    }
    eprint!("{question}");
    let _ = std::io::stderr().flush();
    let mut line = String::new();
    match stdin.lock().read_line(&mut line) {
        Ok(0) | Err(_) => None,
        Ok(_) => Some(line),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::rc::Rc;

    fn dir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("skyfall-consent-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    fn names(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    /// A gate that answers `answers` in order and records each question.
    fn gate(path: &Path, yes: bool, answers: &[Option<&str>]) -> (Gate, Rc<RefCell<Vec<String>>>) {
        let asked = Rc::new(RefCell::new(Vec::new()));
        let log = asked.clone();
        let mut answers: Vec<Option<String>> = answers.iter().map(|a| a.map(String::from)).collect();
        answers.reverse();
        let ask = Box::new(move |q: &str| {
            log.borrow_mut().push(q.to_string());
            answers.pop().flatten()
        });
        (Gate::new(Some(path.to_path_buf()), yes, ask), asked)
    }

    #[test]
    fn enter_accepts_once_per_recipient_set_and_a_new_company_asks_again() {
        let d = dir("sets");
        let path = d.join(".skyfall").join(FILE);
        let mut out = Vec::new();
        let (mut g, asked) = gate(&path, false, &[Some("\n"), Some("")]);
        g.check(&names(&["Anthropic"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 1);
        assert!(asked.borrow()[0].contains("to Anthropic"), "{:?}", asked.borrow());
        // The same set on a later run: no question.
        g.check(&names(&["Anthropic"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 1);
        // A hosted safety check adds OpenAI: ask again, naming what is new.
        g.check(&names(&["Anthropic", "OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 2);
        assert!(asked.borrow()[1].contains("OpenAI is new"), "{:?}", asked.borrow());
        // A subset of what was accepted is covered.
        g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(asked.borrow().len(), 2);
        assert!(out[0].starts_with("consent: accepted for Anthropic"), "{out:?}");
        assert!(out[1].contains("earlier run"), "{out:?}");
        let stored = std::fs::read_to_string(&path).unwrap();
        assert!(stored.contains("Anthropic") && stored.contains("OpenAI"), "{stored}");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(path.parent().unwrap()).unwrap().permissions().mode();
            assert_eq!(mode & 0o077, 0, "~/.skyfall stays private");
            assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        }
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn no_answer_or_a_no_sends_nothing_and_remembers_nothing() {
        let d = dir("refuse");
        let path = d.join(FILE);
        let (mut g, _) = gate(&path, false, &[None, Some("n\n")]);
        let err = g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap_err();
        assert!(err.starts_with("no screen sent") && err.contains("--yes"), "{err}");
        let err = g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap_err();
        assert_eq!(err, "no screen sent: you did not accept");
        assert!(!path.exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn everything_local_still_needs_the_first_yes() {
        let d = dir("local");
        let path = d.join(FILE);
        let (mut g, asked) = gate(&path, false, &[None]);
        assert!(g.check(&[], &mut |_| {}).is_err());
        assert!(asked.borrow()[0].contains("names no hosted service"));
        let (mut g, _) = gate(&path, false, &[Some("y\n")]);
        g.check(&[], &mut |_| {}).unwrap();
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&[], &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty(), "accepted once");
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn yes_on_the_command_line_accepts_without_asking_and_is_kept() {
        let d = dir("yes");
        let path = d.join(FILE);
        let (mut g, asked) = gate(&path, true, &[]);
        let mut out = Vec::new();
        g.check(&names(&["Google"]), &mut |l| out.push(l)).unwrap();
        assert!(asked.borrow().is_empty());
        assert_eq!(out, ["consent: accepted with --yes for Google"]);
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty());
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn a_corrupt_consent_file_asks_again_and_is_replaced() {
        let d = dir("corrupt");
        let path = d.join(FILE);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(&path, b"{not json").unwrap();
        let (mut g, asked) = gate(&path, false, &[None]);
        assert!(g.check(&names(&["OpenAI"]), &mut |_| {}).is_err());
        assert_eq!(asked.borrow().len(), 1, "an unreadable file is no yes");
        let (mut g, _) = gate(&path, false, &[Some("")]);
        g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap();
        let (mut g, asked) = gate(&path, false, &[]);
        g.check(&names(&["OpenAI"]), &mut |_| {}).unwrap();
        assert!(asked.borrow().is_empty(), "the new yes replaced it");
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn a_rejected_save_preserves_the_previous_consent() {
        let d = dir("oversized");
        let path = d.join(FILE);
        let (mut g, _) = gate(&path, true, &[]);
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        assert!(save(&path, &vec![b' '; MAX_BYTES + 1]).is_err());
        assert_eq!(load(&path).unwrap().accepted, BTreeSet::from(["Google".into()]));
        std::fs::write(&path, vec![b' '; MAX_BYTES + 1]).unwrap();
        assert!(g.accepted().is_none());
        std::fs::remove_dir_all(d).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn a_group_writable_legacy_file_needs_a_new_yes_and_is_replaced_privately() {
        use std::os::unix::fs::PermissionsExt;
        let d = dir("legacy");
        let path = d.join(FILE);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(&path, br#"{"accepted":["Google","OpenAI"]}"#).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o664)).unwrap();
        let (mut g, asked) = gate(&path, false, &[Some("yes")]);
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        assert_eq!(asked.borrow().len(), 1);
        assert_eq!(load(&path).unwrap().accepted, BTreeSet::from(["Google".into()]));
        assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        std::fs::remove_dir_all(d).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn linked_consent_is_neither_used_nor_overwritten() {
        let d = dir("linked");
        std::fs::create_dir_all(&d).unwrap();
        let path = d.join(FILE);
        let other = d.join("other");
        let original = br#"{"accepted":["Google"]}"#;
        std::fs::write(&other, original).unwrap();
        for hard in [true, false] {
            if hard {
                std::fs::hard_link(&other, &path).unwrap();
            } else {
                std::os::unix::fs::symlink(&other, &path).unwrap();
            }
            let (mut g, asked) = gate(&path, false, &[Some("yes")]);
            assert!(g.check(&names(&["Google"]), &mut |_| {}).is_err());
            assert_eq!(asked.borrow().len(), 1);
            assert_eq!(std::fs::read(&other).unwrap(), original);
            std::fs::remove_file(&path).unwrap();
        }
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn a_one_time_decision_never_reads_or_changes_earlier_consent() {
        let d = dir("once");
        let path = d.join(FILE);
        let (mut g, _) = gate(&path, true, &[]);
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        let (g, asked) = gate(&path, false, &[Some("yes"), Some("no")]);
        let mut g = g.once();
        g.check(&names(&["Google"]), &mut |_| {}).unwrap();
        assert!(g.check(&names(&["Google"]), &mut |_| {}).is_err());
        assert_eq!(asked.borrow().len(), 2);
        let (g, _) = gate(&path, true, &[]);
        g.once().check(&names(&["OpenAI"]), &mut |_| {}).unwrap();
        assert_eq!(manage(&path, false).unwrap(), "Saved client recipients:\n  Google");
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn inspect_and_clear_distinguish_local_consent_from_no_consent() {
        let d = dir("manage");
        let path = d.join(FILE);
        assert_eq!(manage(&path, false).unwrap(), "No saved client consent.");
        assert!(!d.exists());
        let (mut g, _) = gate(&path, true, &[]);
        g.check(&[], &mut |_| {}).unwrap();
        assert!(manage(&path, false).unwrap().contains("local only"));
        std::fs::write(&path, b"{bad").unwrap();
        assert!(manage(&path, false).is_err());
        assert!(manage(&path, true).unwrap().contains("cleared"));
        assert_eq!(manage(&path, true).unwrap(), "No saved client consent.");
        assert!(!path.exists());
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn the_sharing_line_comes_after_the_yes_only() {
        let d = dir("sharing");
        let path = d.join(FILE);
        let mut out = Vec::new();
        let (g, asked) = gate(&path, false, &[None, Some("")]);
        let mut g = g.sharing("Skyfall is sharing your full screen".into());
        assert!(g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).is_err());
        assert!(out.is_empty(), "{out:?}");
        assert!(asked.borrow()[0].contains("No screen is sent before you accept"));
        g.check(&names(&["OpenAI"]), &mut |l| out.push(l)).unwrap();
        assert_eq!(
            out,
            ["consent: accepted for OpenAI", "Skyfall is sharing your full screen"]
        );
        let _ = std::fs::remove_dir_all(&d);
    }
}
