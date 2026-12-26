//! The layout-only MCP profile exchanges display preferences and one pending suggestion.
//! The window is the only writer of the saved layout library. No game context or caller-supplied paths.
use std::collections::{BTreeMap, HashSet};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::{Map, Value, json};

const IDS: &[&str] = &[
    "banner",
    "session",
    "everyday",
    "benchmarks",
    "launch",
    "setups",
    "mods",
    "cache",
    "diagnostics",
    "folder",
    "profiles",
    "hardware",
    "quick",
    "widget1",
    "widget2",
    "widget3",
    "widget4",
    "widget5",
    "widget6",
    "widget7",
    "widget8",
];
const METRICS: &[&str] = &[
    "profile",
    "viseLatest",
    "viseInstalled",
    "peak",
    "avg",
    "busy",
    "played",
    "hitches",
    "freezes",
    "mods",
    "gpu",
];
const SIZES: &[&str] = &["third", "half", "full"];
const DETAILS: &[&str] = &["compact", "standard", "detailed"];
const WHEN: &[&str] = &["always", "ready", "playing", "after", "issue"];
const PRESETS: &[&str] = &[
    "minimal",
    "standard",
    "performance",
    "modder",
    "tester",
    "studio",
    "custom",
];
const SESSION: &[&str] = &["played", "avg", "busy", "hitches", "freezes", "advice"];
const EVERYDAY: &[&str] = &[
    "Resolution",
    "Upscaler",
    "FrameGen",
    "UpscaleQuality",
    "FrameRate",
    "Overlay",
    "Intro",
];
const MAX: u64 = 8 * 1024 * 1024;
const UNAVAILABLE: &str = "Open this BUNT launcher's Play page once to publish its layout choices.";
const INVALID: &str = "Invalid layout. Use unique section IDs and supported fields, sizes, conditions and positions from get_play_layout.";

#[derive(Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
struct Position {
    x: u16,
    y: u16,
}

#[derive(Serialize, Deserialize, Debug, PartialEq)]
#[serde(deny_unknown_fields)]
struct Tile {
    id: String,
    size: String,
    density: String,
    when: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    fields: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    position: Option<Position>,
    #[serde(skip_serializing_if = "Option::is_none")]
    width: Option<u16>,
    #[serde(skip_serializing_if = "Option::is_none")]
    height: Option<u16>,
    #[serde(skip_serializing_if = "Option::is_none")]
    component: Option<Component>,
}

#[derive(Serialize, Deserialize, Debug, PartialEq)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Component {
    Info {
        title: String,
        fields: Vec<String>,
    },
    Graph {
        title: String,
    },
    Toggle {
        title: String,
        #[serde(rename = "mod")]
        target: String,
    },
}

fn valid_mod(target: &str) -> bool {
    target.len() <= 120
        && target
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
        && target
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b" _().+-".contains(&c))
        && !target.contains("..")
        && target.rsplit_once('.').is_some_and(|(_, ext)| {
            ext.eq_ignore_ascii_case("dll") || ext.eq_ignore_ascii_case("asi")
        })
}

impl Component {
    fn valid(&self) -> bool {
        match self {
            Self::Graph { title } => valid_name(title),
            Self::Toggle { title, target } => valid_name(title) && valid_mod(target),
            Self::Info { title, fields } => {
                let mut seen = HashSet::new();
                valid_name(title)
                    && !fields.is_empty()
                    && fields.len() <= METRICS.len()
                    && fields
                        .iter()
                        .all(|field| METRICS.contains(&field.as_str()) && seen.insert(field))
            }
        }
    }
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.trim() == name
        && name.encode_utf16().count() <= 60
        && !name.chars().any(|c| {
            c.is_control() || matches!(c, '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
        })
}

fn valid(tiles: &[Tile]) -> bool {
    let mut ids = HashSet::new();
    tiles.len() <= IDS.len()
        && tiles.iter().all(|tile| {
            let options: &[&str] = match tile.id.as_str() {
                "session" => SESSION,
                "everyday" => EVERYDAY,
                _ => &[],
            };
            let mut keys = HashSet::new();
            IDS.contains(&tile.id.as_str())
                && ids.insert(&tile.id)
                && tile.width.is_none_or(|v| (250..=1000).contains(&v))
                && tile.height.is_none_or(|v| (80..=1200).contains(&v))
                && (tile.id.starts_with("widget") == tile.component.is_some())
                && tile.component.as_ref().is_none_or(Component::valid)
                && SIZES.contains(&tile.size.as_str())
                && DETAILS.contains(&tile.density.as_str())
                && WHEN.contains(&tile.when.as_str())
                && tile
                    .position
                    .as_ref()
                    .is_none_or(|p| p.x <= 1000 && p.y <= 6000)
                && tile.fields.as_ref().is_none_or(|fields| {
                    !fields.is_empty()
                        && fields
                            .iter()
                            .all(|f| options.contains(&f.as_str()) && keys.insert(f))
                })
        })
}

/// Shared files use the same allowlist as assistant proposals. They contain no runtime facts.
pub fn supported_share(text: &str) -> bool {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Share {
        format: String,
        version: u8,
        name: String,
        tiles: Vec<Tile>,
    }
    let Ok(data) = serde_json::from_str::<Share>(text) else {
        return false;
    };
    let extended = data
        .tiles
        .iter()
        .any(|tile| tile.component.is_some() || tile.width.is_some() || tile.height.is_some());
    matches!(
        data.format.as_str(),
        "bunt-play-layout" | "jaxe-play-layout"
    ) && data.version == if extended { 2 } else { 1 }
        && valid_name(&data.name)
        && valid(&data.tiles)
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Snapshot {
    active: String,
    layouts: BTreeMap<String, Vec<Tile>>,
}

impl Snapshot {
    fn valid(&self) -> bool {
        self.layouts.contains_key(&self.active)
            && self.layouts.iter().all(|(key, tiles)| {
                (PRESETS.contains(&key.as_str())
                    || key.strip_prefix("saved:").is_some_and(valid_name))
                    && valid(tiles)
            })
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Draft {
    id: String,
    name: String,
    tiles: Vec<Tile>,
    previous: Option<Vec<Tile>>,
}

fn root() -> Result<PathBuf, &'static str> {
    let base = if cfg!(windows) {
        PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or(UNAVAILABLE)?)
    } else {
        PathBuf::from(std::env::var_os("HOME").ok_or(UNAVAILABLE)?)
            .join("Library/Application Support")
    };
    Ok(base.join("BUNT").join(if crate::is_preview() {
        "preview-layouts"
    } else {
        "play-layouts"
    }))
}

fn read<T: DeserializeOwned>(path: &Path) -> Option<T> {
    let mut bytes = vec![];
    std::fs::File::open(path)
        .ok()?
        .take(MAX + 1)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() as u64 > MAX {
        return None;
    }
    serde_json::from_slice(&bytes).ok()
}

fn write(dir: &Path, file: &str, data: &impl Serialize) -> Result<(), &'static str> {
    let bytes = serde_json::to_vec(data).map_err(|_| INVALID)?;
    if bytes.len() as u64 > MAX {
        return Err(INVALID);
    }
    crate::files::write_whole(&dir.join(file), &bytes)
        .map_err(|_| "Could not save local layout data.")
}

fn pending(dir: &Path) -> Option<Draft> {
    let draft: Draft = read(&dir.join("draft.json"))?;
    if !valid_name(&draft.name)
        || !valid(&draft.tiles)
        || draft.previous.as_ref().is_some_and(|old| !valid(old))
        || draft.id.len() > 60
        || !draft.id.chars().all(|c| c.is_ascii_digit() || c == '-')
        || read::<String>(&dir.join("reviewed.json")).as_deref() == Some(&draft.id)
    {
        return None;
    }
    Some(draft)
}

fn sync(
    dir: &Path,
    snapshot: Option<Snapshot>,
    reviewed: Option<String>,
) -> Result<Option<Draft>, &'static str> {
    if let Some(data) = snapshot {
        if !data.valid() {
            return Err(INVALID);
        }
        write(dir, "layouts.json", &data)?;
    }
    if let Some(id) = reviewed
        && pending(dir).is_some_and(|draft| draft.id == id)
    {
        write(dir, "reviewed.json", &id)?;
    }
    Ok(pending(dir))
}

#[tauri::command(async)]
pub fn play_layout_sync(
    snapshot: Option<Snapshot>,
    reviewed: Option<String>,
) -> Result<Option<Draft>, &'static str> {
    sync(&root()?, snapshot, reviewed)
}

fn snapshot(dir: &Path) -> Result<Snapshot, &'static str> {
    read::<Snapshot>(&dir.join("layouts.json"))
        .filter(Snapshot::valid)
        .ok_or(UNAVAILABLE)
}

pub fn inspect(args: &Map<String, Value>) -> Result<Value, String> {
    let dir = root()?;
    let data = snapshot(&dir)?;
    let key = match args.get("layout") {
        Some(value) => value.as_str().ok_or("Pass a layout key.")?,
        None => &data.active,
    };
    let tiles = data
        .layouts
        .get(key)
        .ok_or("Unknown layout. Omit layout to list the available keys.")?;
    Ok(json!({
        "active":data.active, "available":data.layouts.keys().collect::<Vec<_>>(), "layout":key,
        "tiles":tiles, "pending":pending(&dir).map(|p| json!({"name":p.name,"tiles":p.tiles})),
        "sections": IDS, "sizes": SIZES, "density": DETAILS, "when":WHEN,
        "fields":{"session":SESSION,"everyday":EVERYDAY},
        "components":{
            "slots":"Use a unique widget1 through widget8 ID for each component. Include component only on these slots. Always supply a title.",
            "info":{"fields": METRICS,"example":{"kind":"info","title":"Run snapshot","fields":["profile","viseLatest","peak"]}},
            "graph":{"kind":"graph","title":"Last session FPS"},
            "toggle":{"kind":"toggle","title":"Night Traffic","mod":"night-traffic.asi"},
            "rules":"profile is the active save profile, viseLatest is the last known release, peak is the highest five-second reading. A graph shows last-session FPS. For a toggle use an exact mod filename provided by the player. The player can pick a different mod during review. Never supply a path or a desired switch state."
        },
        "resize":"Optional width is 250–1000 thousandths of the row. Optional height is a minimum of 80–1200 CSS pixels. Content may grow.",
        "placement":"Omit position for automatic rows. For free placement use position.x from 0 (left) to 1000 (right) across available travel, and position.y from 0 to 6000 pixels. Cards move down to avoid collisions. Leave Play and folder recovery to the launcher.",
        "workflow":"Read the target before editing. Create a named copy of a preset. For edit use the name without saved:. The user approves in Play."
    }))
}

pub fn arguments() -> Value {
    json!({"properties":{
        "mode":{"type":"string","enum":["create","edit"]},
        "name":{"type":"string","minLength":1,"maxLength":60},
        "tiles":{"type":"array","maxItems":IDS.len(),"minItems":1,"items":{
            "type":"object","additionalProperties":false,
            "required":["id","size","density","when"],
            "properties":{
                "id":{"type":"string","enum":IDS}, "size":{"type":"string","enum":SIZES},
                "density":{"type":"string","enum":DETAILS}, "when":{"type":"string","enum":WHEN},
                "fields":{"type":"array","minItems":1,"uniqueItems":true,"items":{"type":"string"},
                    "description":"Only for session and everyday. Use the field names returned by get_play_layout."},
                "width":{"type":"integer","minimum":250,"maximum":1000},
                "height":{"type":"integer","minimum":80,"maximum":1200},
                "component":{"type":"object","additionalProperties":false,"required":["kind","title"],
                    "description":"Required on widget1 to widget8 only. Info requires fields. Graph takes the title alone. Toggle requires mod. Do not send code or switch states.",
                    "properties":{
                        "kind":{"type":"string","enum":["info","graph","toggle"]},
                        "title":{"type":"string","minLength":1,"maxLength":60},
                        "fields":{"type":"array","minItems":1,"maxItems":METRICS.len(),"uniqueItems":true,"items":{"type":"string","enum":METRICS}},
                        "mod":{"type":"string","maxLength":120,"description":"Installed DLL or ASI basename, never a path."}
                    }
                },
                "position":{"type":"object","additionalProperties":false,"required":["x","y"],
                    "properties":{"x":{"type":"integer","minimum":0,"maximum":1000},"y":{"type":"integer","minimum":0,"maximum":6000}}}
            }
        }}
    },"required":["mode","name","tiles"]})
}

pub fn propose(args: &Map<String, Value>) -> Result<Value, String> {
    propose_at(&root()?, args)
}

fn propose_at(dir: &Path, args: &Map<String, Value>) -> Result<Value, String> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Request {
        mode: String,
        name: String,
        tiles: Vec<Tile>,
    }
    let Request { mode, name, tiles } =
        serde_json::from_value(Value::Object(args.clone())).map_err(|_| INVALID)?;
    if !valid_name(&name) || !valid(&tiles) || tiles.is_empty() {
        return Err(INVALID.into());
    }
    let mut data = snapshot(dir)?;
    let key = format!("saved:{name}");
    let previous = match mode.as_str() {
        "edit" => Some(data.layouts.remove(&key).ok_or(
            "Edit requires an exact saved layout name. Create a named copy for a preset.",
        )?),
        "create" => {
            if data.layouts.keys().any(|k| {
                k.strip_prefix("saved:").unwrap_or(k).to_lowercase() == name.to_lowercase()
            }) {
                return Err(
                    "Name already in use. Choose another or edit the existing named layout.".into(),
                );
            }
            None
        }
        _ => return Err("Choose create or edit.".into()),
    };
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| UNAVAILABLE)?
        .as_nanos();
    let draft = Draft {
        id: format!("{}-{stamp}", std::process::id()),
        name,
        tiles,
        previous,
    };
    write(dir, "draft.json", &draft)?;
    Ok(
        json!({"status":"awaiting_review","name":draft.name,"sections":draft.tiles.len(),
        "next":"In the launcher, open Play, review the proposal and choose Save layout or Cancel."}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn proposals_are_separate_from_saved_layouts_and_only_the_reviewed_id_is_cleared() {
        let test = crate::testing::ctx("layout-draft");
        let tile = json!({"id":"session","size":"full","density":"detailed","when":"after","fields":["avg","freezes"],"position":{"x":200,"y":110}});
        let original =
            json!({"active":"standard","layouts":{"standard":[],"saved:Evening":[tile]}});
        let dir = test.dir();
        sync(
            dir,
            Some(serde_json::from_value(original.clone()).unwrap()),
            None,
        )
        .unwrap();
        let request = |mode: &str, name: &str, tiles: Value| {
            let input = json!({"mode":mode,"name":name,"tiles":tiles});
            propose_at(dir, input.as_object().unwrap())
        };
        request("create", "New", json!([tile])).unwrap();
        let first = pending(dir).unwrap();
        assert!(first.previous.is_none());
        assert!(request("create", "evening", json!([tile])).is_err());
        assert!(request("edit", "Unknown", json!([tile])).is_err());
        assert!(request("edit", "Evening", json!([tile, tile])).is_err());
        for (key, value) in [
            ("fields", json!(["Intro"])),
            ("id", json!("unknown")),
            ("path", json!("file")),
            ("position", json!({"x":1001,"y":0})),
        ] {
            let mut bad = tile.clone();
            bad[key] = value;
            assert!(request("create", "Other", json!([bad])).is_err());
        }
        assert_eq!(pending(dir).unwrap().id, first.id);
        request("edit", "Evening", json!([tile])).unwrap();
        let second = sync(dir, None, Some(first.id)).unwrap().unwrap();
        assert_eq!(second.previous.as_ref(), Some(&second.tiles));
        assert!(sync(dir, None, Some(second.id)).unwrap().is_none());
        assert_eq!(
            serde_json::to_value(snapshot(dir).unwrap()).unwrap(),
            original
        );
    }
}
