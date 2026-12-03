//! OUTPERF1: `args.slim` 응답은 화면이 쓰는 블록 필드만 담고, 마크다운·저장 내용은 전체 응답과 같다.
use outliner_core::handle_request;
use serde_json::{json, Value};

const TEXT: &str = "# 제목\r\n- TODO 첫 [[Home]] #태그\r\n  id:: a-1\r\n  - 둘\r\n- 셋";

fn ask(op: &str, slim: bool, mut args: Value) -> Value {
    args["slim"] = json!(slim);
    let path = args.get("path").cloned();
    let out = handle_request(json!({"id": 1, "op": op, "document": TEXT, "args": args}));
    assert_eq!(out["ok"], true, "{op} {path:?}: {out}");
    out["result"].clone()
}

fn projected(document: &Value) -> Value {
    let blocks: Vec<Value> = document["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|b| {
            let mut one = json!({"id": b["id"], "text": b["text"], "indent": b["indent"]});
            if b["folded"] == true {
                one["folded"] = json!(true);
            }
            if !b["status"].is_null() {
                one["status"] = b["status"].clone();
            }
            if !b["page_links"].as_array().unwrap().is_empty() {
                one["page_links"] = b["page_links"].clone();
            }
            one
        })
        .collect();
    json!({ "blocks": blocks })
}

#[test]
fn slim_key_edit_parse_and_load_keep_only_screen_fields() {
    let file = std::env::temp_dir().join(format!("outperf1-slim-{}.md", std::process::id()));
    std::fs::write(&file, TEXT).unwrap();
    let path = file.to_str().unwrap();
    for (op, args) in [
        ("key", json!({"action": "enter", "block": 0, "start": 1, "end": 1, "folded": [0]})),
        ("key", json!({"action": "toggle_collapse", "block": 0})),
        ("edit", json!({"action": "set_text", "block_id": 2, "text": "바꿈"})),
        ("insert_block_ref", json!({"block_id": 1, "target": "a-1"})),
        ("load", json!({ "path": path })),
    ] {
        let full = ask(op, false, args.clone());
        let mut slim = ask(op, true, args);
        assert!(full["document"]["original"].is_string(), "{op}: 기본 응답은 전과 같다");
        assert_eq!(slim["document"], projected(&full["document"]), "{op}");
        slim["document"] = full["document"].clone();
        assert_eq!(slim, full, "{op}: 문서 밖의 값은 같다");
    }
    assert_eq!(ask("parse", true, json!({})), projected(&ask("parse", false, json!({}))));
    std::fs::remove_file(file).unwrap();
}
