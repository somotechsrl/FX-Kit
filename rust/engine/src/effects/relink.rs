//! Plug-ins of a Carla project that moved on this computer: a project names
//! each one by file path or LV2 URI, and both may change after it was saved.
//! Works on bytes: some plug-ins keep names that are not UTF-8.
use super::{
    lv2,
    plugins::{Format, installed_file},
};
use std::{ops::Range, path::Path};

fn tag(data: &[u8], within: Range<usize>, name: &str) -> Option<Range<usize>> {
    let find = |from: usize, text: &str| {
        data[from..within.end]
            .windows(text.len())
            .position(|w| w == text.as_bytes())
            .map(|at| from + at)
    };
    let open = format!("<{name}>");
    let start = find(within.start, &open)? + open.len();
    Some(start..find(start, &format!("</{name}>"))?)
}
fn value(data: &[u8], within: &Range<usize>, name: &str) -> Option<(Range<usize>, String)> {
    let at = tag(data, within.clone(), name)?;
    let text = std::str::from_utf8(&data[at.clone()]).ok()?;
    let text = quick_xml::escape::unescape(text).ok()?.into_owned();
    Some((at, text))
}
/// The `<Info>` of every plug-in, in order.
fn plugins(project: &[u8]) -> Vec<Range<usize>> {
    let mut found = vec![];
    let mut from = 0;
    while let Some(info) = tag(project, from..project.len(), "Info") {
        from = info.end;
        found.push(info);
    }
    found
}
/// The names of the plug-ins, in order.
pub fn names(project: &[u8]) -> Vec<String> {
    plugins(project)
        .iter()
        .filter_map(|info| Some(value(project, info, "Name")?.1))
        .collect()
}
/// Carla numbers the copies of a plug-in: "Name (2)".
fn plain(name: &str) -> &str {
    name.strip_suffix(')')
        .and_then(|n| n.rsplit_once(" ("))
        .filter(|(_, n)| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
        .map_or(name, |(name, _)| name)
}

/// `project` with every plug-in that is no longer where it was, but is
/// installed elsewhere, pointing to the present place.
pub fn relink(project: Vec<u8>) -> Vec<u8> {
    relink_with(project, installed_file, || {
        lv2::installed(&lv2::search_path())
    })
}
fn relink_with(
    mut project: Vec<u8>,
    file: impl Fn(Format, &str) -> Option<String>,
    lv2: impl Fn() -> lv2::Installed,
) -> Vec<u8> {
    let mut known = None;
    // From the last: a replacement must not move the ones still to come.
    for info in plugins(&project).into_iter().rev() {
        let Some((_, kind)) = value(&project, &info, "Type") else {
            continue;
        };
        let format = match kind.as_str() {
            "LV2" => Format::Lv2,
            "LADSPA" => Format::Ladspa,
            "DSSI" => Format::Dssi,
            "VST2" => Format::Vst2,
            "VST3" => Format::Vst3,
            _ => continue,
        };
        let (at, present) = if format == Format::Lv2 {
            let (Some((at, uri)), Some((_, name))) = (
                value(&project, &info, "URI"),
                value(&project, &info, "Name"),
            ) else {
                continue;
            };
            let known = known.get_or_insert_with(&lv2);
            if known.has(&uri) {
                continue;
            }
            (at, known.named(&name).or_else(|| known.named(plain(&name))))
        } else {
            let Some((at, path)) = value(&project, &info, "Binary") else {
                continue;
            };
            if Path::new(&path).exists() {
                continue;
            }
            let name = path.rsplit(['/', '\\']).next().unwrap_or_default();
            (at, file(format, name))
        };
        if let Some(present) = present {
            let present = quick_xml::escape::escape(present.as_str()).into_owned();
            project.splice(at, present.into_bytes());
        }
    }
    project
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn bundle(root: &Path, folder: &str, uri: &str, name: &str) {
        let bundle = root.join(folder);
        fs::create_dir_all(&bundle).unwrap();
        fs::write(
            bundle.join("manifest.ttl"),
            format!(
                "@prefix lv2: <http://lv2plug.in/ns/lv2core#>. @prefix doap: \
                 <http://usefulinc.com/ns/doap#>. <{uri}> a lv2:Plugin; doap:name \"{name}\" ."
            ),
        )
        .unwrap();
    }
    fn project(plugins: &[(&str, &str, &str, &str)]) -> Vec<u8> {
        let mut text = b"<CARLA-PROJECT>\n".to_vec();
        for (kind, name, tag, place) in plugins {
            text.extend(
                format!(
                    "<Plugin><Info><Type>{kind}</Type><Name>{name}</Name><{tag}>{place}</{tag}>\
                     </Info><Data><Parameter><Name>URI</Name></Parameter>"
                )
                .bytes(),
            );
            text.extend(b"\xff</Data></Plugin>\n");
        }
        text.extend(b"</CARLA-PROJECT>\n");
        text
    }

    #[test]
    fn plugins_that_moved_are_found_again() {
        let root = tempfile::tempdir().unwrap();
        bundle(root.path(), "trainer.lv2", "urn:new:trainer", "Trainer");
        bundle(root.path(), "eq.lv2", "urn:eq", "EQ");
        bundle(root.path(), "twin-a.lv2", "urn:twin:a", "Twin");
        bundle(root.path(), "twin-b.lv2", "urn:twin:b", "Twin");
        let here = root.path().join("here.so");
        fs::write(&here, "").unwrap();
        let here = here.to_str().unwrap();
        let with = |trainer, amp| {
            project(&[
                ("LV2", "Trainer (2)", "URI", trainer),
                ("LV2", "My own name", "URI", "urn:eq"),
                ("LV2", "Twin", "URI", "urn:twin:old"),
                ("LV2", "Gone", "URI", "urn:gone"),
                ("VST3", "Amp", "Binary", amp),
                ("VST2", "Here", "Binary", here),
                ("VST2", "Lost", "Binary", "/old/lost.so"),
                ("JACK", "App", "Filename", "/old/amp.vst3"),
            ])
        };
        let run = |project| {
            relink_with(
                project,
                |format, name| {
                    (format == Format::Vst3 && name == "a&b.vst3")
                        .then(|| "/new & here/a&b.vst3".into())
                },
                || lv2::installed(&[root.path().into()]),
            )
        };
        let expected = with("urn:new:trainer", "/new &amp; here/a&amp;b.vst3");
        for old in ["/old/a&amp;b.vst3", r"C:\VST3\a&amp;b.vst3"] {
            assert_eq!(run(with("urn:old:trainer", old)), expected);
        }
        let current = project(&[("LV2", "EQ", "URI", "urn:eq")]);
        assert_eq!(run(current.clone()), current);
        assert_eq!(names(&expected)[..2], ["Trainer (2)", "My own name"]);
    }
}
