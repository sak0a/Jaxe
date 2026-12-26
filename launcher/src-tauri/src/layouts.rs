//! Play layout sharing. The window never supplies a path. Only the system file picker can select one.
use std::io::Read;
use std::path::Path;
use tauri_plugin_dialog::DialogExt;

const LIMIT: usize = 16 * 1024;

fn json_file(path: &Path) -> bool {
    path.extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("json"))
}

fn supported(text: &str) -> bool {
    text.len() <= LIMIT && crate::layout_bridge::supported_share(text)
}

fn read(path: &Path) -> Result<String, ()> {
    if !json_file(path) || !path.is_file() {
        return Err(());
    }
    let mut text = String::new();
    std::fs::File::open(path)
        .map_err(|_| ())?
        .take((LIMIT + 1) as u64)
        .read_to_string(&mut text)
        .map_err(|_| ())?;
    if !supported(&text) {
        return Err(());
    }
    Ok(text)
}

fn write(path: &Path, text: &str) -> Result<(), ()> {
    if !json_file(path) || !supported(text) {
        return Err(());
    }
    crate::files::write_whole(path, text.as_bytes()).map_err(|_| ())
}

#[tauri::command(async)]
pub fn import_play_layout(window: tauri::WebviewWindow) -> Result<Option<String>, ()> {
    let choice = window
        .dialog()
        .file()
        .set_parent(&window)
        .add_filter("BUNT Play", &["json"])
        .blocking_pick_file();
    choice
        .map(|path| read(&path.into_path().map_err(|_| ())?))
        .transpose()
}

fn suggested_name(text: &str) -> Result<String, ()> {
    if !supported(text) {
        return Err(());
    }
    let data: serde_json::Value = serde_json::from_str(text).map_err(|_| ())?;
    let name: String = data["name"]
        .as_str()
        .ok_or(())?
        .chars()
        .take(60)
        .map(|c| {
            if c.is_alphanumeric() || matches!(c, ' ' | '_' | '-') {
                c
            } else {
                '_'
            }
        })
        .collect();
    Ok(format!("BUNT Play - {name}.json"))
}

#[tauri::command(async)]
pub fn export_play_layout(window: tauri::WebviewWindow, text: String) -> Result<bool, ()> {
    let Some(choice) = window
        .dialog()
        .file()
        .set_parent(&window)
        .add_filter("BUNT Play", &["json"])
        .set_file_name(suggested_name(&text)?)
        .blocking_save_file()
    else {
        return Ok(false);
    };
    write(&choice.into_path().map_err(|_| ())?, &text)?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;
    const LAYOUT: &str = r#"{"format":"jaxe-play-layout","version":1,"name":"Evening","tiles":[]}"#;

    #[test]
    fn portable_components_cannot_invoke_a_mod_or_supply_a_path() {
        let test = crate::testing::ctx("layout-share-cards");
        let file = test.dir().join("Custom.json");
        let layout=serde_json::json!({"format":"bunt-play-layout","version":2,"name":"Custom","tiles":[
            {"id":"widget1","size":"full","density":"standard","when":"always","width":667,"height":184,
             "component":{"kind":"toggle","title":"Traffic","mod":"night-traffic.asi"}}
        ]}).to_string();
        write(&file, &layout).unwrap();
        assert_eq!(read(&file).unwrap(), layout);
        assert!(write(&file, &layout.replace("night-traffic.asi", "../file.asi")).is_err());
        assert!(
            write(
                &file,
                &layout.replace(r#""toggle""#, r#""toggle","on":true"#)
            )
            .is_err()
        );
        assert_eq!(read(&file).unwrap(), layout);
    }

    #[test]
    fn layout_round_trip_and_bad_files() {
        let test = crate::testing::ctx("layout-share");
        let path = test.dir().join("Evening.json");
        assert_eq!(
            suggested_name(&LAYOUT.replace("Evening", "A/B")).unwrap(),
            "BUNT Play - A_B.json"
        );
        write(&path, LAYOUT).unwrap();
        assert_eq!(read(&path).unwrap(), LAYOUT);
        assert!(write(&path, "{}").is_err());
        assert_eq!(read(&path).unwrap(), LAYOUT);
        assert!(write(&path.with_extension("ini"), LAYOUT).is_err());
        assert!(read(&test.file("other.json", "{}")).is_err());
        assert!(read(&test.file("big.json", format!("{LAYOUT}{}", " ".repeat(LIMIT)))).is_err());
    }
}
