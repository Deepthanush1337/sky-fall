//! Treat model replies, service names and diagnostics as plain text. A remote
//! string must not move the cursor or start another line of status output.

pub(crate) fn changes_layout(c: char) -> bool {
    c.is_control()
        || matches!(
            c,
            '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}'
        )
}

pub(crate) fn line(raw: String) -> String {
    if !raw.contains(changes_layout) {
        return raw;
    }
    let mut out = String::with_capacity(raw.len());
    for c in raw.chars() {
        if changes_layout(c) {
            out.extend(c.escape_default());
        } else {
            out.push(c);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn readable_unicode_stays_intact_while_controls_are_visible() {
        let label = "窗口 · إشعار · café · 👩‍💻";
        assert_eq!(line(label.into()), label);
        let rendered = line("say: one\r\ntwo\t\x1b[2J\u{9b}\u{2028}\u{202e}end".into());
        assert_eq!(rendered, r"say: one\r\ntwo\t\u{1b}[2J\u{9b}\u{2028}\u{202e}end");
        assert!(!rendered.contains(changes_layout));
    }
}
