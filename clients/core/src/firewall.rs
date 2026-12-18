//! Local only. Reject malformed rules, and filter matching accessibility data as well as pixels.
use crate::privacy::AxNode;

type Rect = [i64; 4];

#[derive(Default)]
pub struct Policy {
    pub pins: Vec<Rect>,
    pub apps: Vec<String>,
    pub scan: bool,
}

impl Policy {
    pub fn load() -> Result<Self, String> {
        fn value(key: &str) -> Result<String, String> {
            std::env::var_os(key)
                .unwrap_or_default()
                .into_string()
                .map_err(|_| format!("invalid {key}"))
        }
        Self::parse(
            &value("SKYFALL_REDACT_RECTS")?,
            &value("SKYFALL_NEVER_SHARE")?,
            &value("SKYFALL_SCAN_TEXT")?,
        )
    }

    pub fn parse(regions: &str, apps: &str, scan: &str) -> Result<Self, String> {
        let mut p = Self {
            scan: match scan {
                "" | "0" => false,
                "1" => true,
                _ => return Err("invalid text scan option".into()),
            },
            ..Self::default()
        };
        if !apps.is_empty() {
            for name in apps.split(',') {
                let clean = name.trim().to_lowercase();
                if clean.is_empty() || clean.contains(['\\', '/']) {
                    return Err("expected executable names".into());
                }
                p.apps.push(clean);
            }
        }
        if !regions.is_empty() {
            for value in regions.split(';') {
                let r: Vec<_> = value
                    .split(',')
                    .map(|s| s.trim().parse::<i32>().map(i64::from))
                    .collect::<Result<_, _>>()
                    .map_err(|_| "invalid redact region")?;
                if r.len() != 4 || r[2] <= 0 || r[3] <= 0 {
                    return Err("invalid redact dimensions".into());
                }
                p.pins.push([r[0], r[1], r[2], r[3]]);
            }
        }
        Ok(p)
    }

    pub fn deny(&self, name: &str) -> bool {
        let n = name.to_lowercase();
        self.apps
            .iter()
            .any(|a| a.trim_end_matches(".exe") == n.trim_end_matches(".exe"))
    }

    pub fn mapped(&self, region: [f64; 4], frame: [u32; 2]) -> Vec<Rect> {
        self.pins
            .iter()
            .map(|r| map(r.map(|n| n as f64), region, frame))
            .collect()
    }
}

pub fn map(r: [f64; 4], region: [f64; 4], frame: [u32; 2]) -> Rect {
    // Round outward at both edges. Rounding just the width drops the
    // last covered pixel when the mapped origin lies between pixels.
    let span = |pos: f64, length: f64, origin: f64, scale: f64| {
        let start = ((pos - origin) * scale).floor() as i64;
        let end = ((pos - origin + length) * scale).ceil() as i64;
        (start, end.saturating_sub(start))
    };
    let (x, w) = span(r[0], r[2], region[0], frame[0] as f64 / region[2]);
    let (y, h) = span(r[1], r[3], region[1], frame[1] as f64 / region[3]);
    [x, y, w, h]
}

pub fn sensitive(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    if ["sk-", "ghp_", "aiza", "bearer "]
        .iter()
        .any(|prefix| lower.contains(prefix))
    {
        return true;
    }
    let mut digits = 0;
    for c in text.chars() {
        if c.is_ascii_digit() {
            digits += 1;
            if digits >= 13 {
                return true;
            }
        } else if c != ' ' && c != '-' {
            digits = 0;
        }
    }
    false
}

pub fn protected(node: &AxNode) -> bool {
    node.secure
        || [&node.title, &node.label, &node.id, &node.value, &node.placeholder]
            .into_iter()
            .flatten()
            .any(|s| sensitive(s))
}

pub fn masks(nodes: &[AxNode], out: &mut Vec<Rect>) -> Result<(), String> {
    collect_masks(nodes, out, true)
}

pub fn password_masks(nodes: &[AxNode], out: &mut Vec<Rect>) -> Result<(), String> {
    collect_masks(nodes, out, false)
}

fn collect_masks(nodes: &[AxNode], out: &mut Vec<Rect>, scan: bool) -> Result<(), String> {
    for node in nodes {
        if node.secure || (scan && protected(node)) {
            if node.rect[2] <= 0 || node.rect[3] <= 0 {
                return Err("protected field without bounds".into());
            }
            out.push(node.rect);
        } else {
            collect_masks(&node.children, out, scan)?;
        }
    }
    Ok(())
}

pub fn hide(nodes: &mut [AxNode], pins: &[Rect]) {
    for n in nodes {
        let [x, y, w, h] = n.rect;
        if pins.iter().any(|&[a, b, c, d]| {
            x < a.saturating_add(c) && a < x.saturating_add(w) && y < b.saturating_add(d) && b < y.saturating_add(h)
        }) {
            // Containers can span the whole frame. Drop the entire subtree rather than leak a label.
            n.secure = true;
        } else {
            hide(&mut n.children, pins);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn password_masking_does_not_require_text_scanning() {
        let mut field = AxNode {
            secure: true,
            rect: [10, 20, 30, 40],
            ..Default::default()
        };
        let root = AxNode {
            title: Some("sk-example".into()),
            children: vec![field.clone()],
            ..Default::default()
        };
        let mut out = vec![];
        password_masks(&[root], &mut out).unwrap();
        assert_eq!(out, vec![field.rect]);
        field.rect[2] = 0;
        assert!(password_masks(&[field], &mut out).is_err());
    }

    #[test]
    fn pins_hide_elements_on_every_partially_covered_pixel() {
        let policy = Policy::parse("-99,21,20,20", "", "").unwrap();
        let pins = policy.mapped([-100., 20., 200., 200.], [100, 100]);
        assert_eq!(pins, [[0, 0, 11, 11]]);
        let mut nodes = [[0, 0, 1, 1], [10, 10, 1, 1], [11, 10, 1, 1], [10, 11, 1, 1]].map(|rect| AxNode {
            rect,
            ..Default::default()
        });
        hide(&mut nodes, &pins);
        assert_eq!(nodes.map(|n| n.secure), [true, true, false, false]);
    }

    #[test]
    fn pins_crossing_the_capture_origin_cover_the_visible_edge() {
        assert_eq!(
            map([-1., -1., 2., 2.], [0., 0., 600., 400.], [300, 200]),
            [-1, -1, 2, 2]
        );
    }

    #[test]
    fn local_masks() {
        for text in [
            "sk-example",
            "ghp_example",
            "AIzaExample",
            "BEARER example",
            "1234 5678 9012 3456",
        ] {
            assert!(sensitive(text));
        }
        assert!(!sensitive("hello world"));
        let p = Policy::parse("-90,24,50,120;0,0,5,5", "Calendar,notes.exe", "1").unwrap();
        assert!(p.deny("CALENDAR.exe") && p.deny("Notes") && !p.deny("notepad"));
        assert_eq!(p.mapped([-100., 20., 200., 200.], [100, 100])[0], [5, 2, 25, 60]);
        for invalid in ["", "1,2,3", "1,2,3,0", "1,2,-3,4", "x,0,2,2"] {
            assert!(Policy::parse(&format!("{invalid};1,1,1,1"), "", "").is_err());
        }
    }
}
