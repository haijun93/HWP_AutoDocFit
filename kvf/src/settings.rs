//! kvf 설정만 읽고 쓴다. kagent 설정은 단축키 비교용 읽기 전용이다.
use crate::{json::{self,Value},hotkey};
use std::path::Path;
#[derive(Clone,Debug,PartialEq)]
pub struct Settings {pub hotkey:String,pub tray:bool,pub sticky:bool,pub rect:Option<[i32;4]>,pub last_box:Option<i64>}
impl Default for Settings {fn default()->Self{Self{hotkey:"Win+Shift+F".into(),tray:true,sticky:false,rect:None,last_box:None}}}
impl Settings {
 pub fn parse(text:&str)->Self {
  let mut s=Self::default();let Some(v)=json::parse(text.strip_prefix('\u{feff}').unwrap_or(text)) else{return s};
  if let Some(h)=v.str("hotkey").filter(|h|h.chars().count()<=40){s.hotkey=h.into();}
  s.tray=v.bool("tray").unwrap_or(true);s.sticky=v.bool("sticky").unwrap_or(false);
  s.last_box=v.num("last_box").filter(|n|n.fract()==0.0&&*n>0.0&&*n<9e15).map(|n|n as i64);
  let nums:Option<Vec<i32>>=["x","y","width","height"].iter().map(|k|v.num(k).filter(|n|n.fract()==0.0&&n.abs()<=100000.0).map(|n|n as i32)).collect();
  if let Some(n)=nums {if (360..=10000).contains(&n[2])&&(160..=10000).contains(&n[3]){s.rect=Some([n[0],n[1],n[2],n[3]]);}}
  s
 }
 /// 파일이 없거나 내용이 잘못되면 Ok(기본값 보충). 있는데 열지 못하면 Err.
 pub fn try_load(path:&Path)->std::io::Result<Self>{Ok(read_bytes(path)?.and_then(|b|String::from_utf8(b).ok()).map(|s|Self::parse(&s)).unwrap_or_default())}
 /// 읽기 전용. 이 값을 파일에 다시 쓰는 곳은 `try_load` 를 쓴다.
 pub fn load(path:&Path)->Self{Self::try_load(path).unwrap_or_default()}
 pub fn value(&self)->Value {
  let mut v=vec![("hotkey",self.hotkey.clone().into()),("tray",self.tray.into()),("sticky",self.sticky.into()),("last_box",self.last_box.map(Value::from).unwrap_or(Value::Null))];
  if let Some(r)=self.rect{for (k,n) in ["x","y","width","height"].into_iter().zip(r){v.push((k,Value::from(n as i64)));}}
  Value::obj(v)
 }
 /// 패널 배치 등 이 구조체에 없는 값은 파일의 것을 둔다.
 pub fn save(&self,path:&Path)->std::io::Result<bool>{store(path,self,None)}
}
/// 창을 닫거나 옮길 때의 저장. 파일을 열지 못하면 쓰지 않는다.
pub fn save_window(path:&Path,sticky:bool,last_box:Option<i64>,rect:Option<[i32;4]>)->std::io::Result<bool>{
 let mut s=Settings::try_load(path)?;s.sticky=sticky;s.last_box=last_box.or(s.last_box);if rect.is_some(){s.rect=rect;}
 s.save(path)
}
/// 패널 배치 저장. 배치가 아닌 값은 파일의 것을 둔다. 파일을 열지 못하면 쓰지 않는다.
pub fn save_layout(path:&Path,layout:&crate::vf_layout::Layout)->std::io::Result<bool>{store(path,&Settings::try_load(path)?,Some(layout.value()))}
const BASE_KEYS:[&str;8]=["hotkey","tray","sticky","last_box","x","y","width","height"];
const LAYOUT_KEYS:[&str;6]=["layout_version","panel_count","layout","active_panel","split","panels"];
fn read_bytes(path:&Path)->std::io::Result<Option<Vec<u8>>>{
 match std::fs::read(path){Ok(b)=>Ok(Some(b)),Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(None),Err(e)=>Err(e)}
}
fn object(bytes:&[u8])->Option<Vec<(String,Value)>>{
 let text=std::str::from_utf8(bytes).ok()?;
 match json::parse(text.strip_prefix('\u{feff}').unwrap_or(text))?{Value::Obj(entries)=>Some(entries),_=>None}
}
/// 배치 값이 있으면 읽을 때 통째로 버려지지 않는 모양인가.
fn layout_intact(file:&Value)->bool{
 if LAYOUT_KEYS.iter().all(|k|file.get(k).is_none()){return true}
 file.num("panel_count").is_some_and(|n|n.fract()==0.0&&(1.0..=4.0).contains(&n))
  &&file.get("layout_version").is_none_or(|v|matches!(v,Value::Num(n) if *n<=1.0))
  &&file.get("panels").is_none_or(|v|matches!(v,Value::Arr(_)))
  &&file.get("split").is_none_or(|v|matches!(v,Value::Obj(_)))
}
/// 파일에 있는 값을 모두 그대로 읽을 수 있는가.
fn intact(bytes:&[u8])->bool{
 let Some(entries)=object(bytes) else{return false};
 let file=Value::Obj(entries);
 let kept=Settings::parse(&json::to_string(&file)).value();
 BASE_KEYS.iter().all(|k|file.get(k).is_none_or(|v|kept.get(k)==Some(v)))&&layout_intact(&file)
}
/// `layout` 이 없으면 파일의 배치를 둔다(읽지 못하는 배치는 사본에만 남긴다).
fn store(path:&Path,base:&Settings,layout:Option<Value>)->std::io::Result<bool>{
 let mut entries=read_bytes(path)?.as_deref().and_then(object).unwrap_or_default();
 let keep_layout=layout.is_none()&&layout_intact(&Value::Obj(entries.clone()));
 entries.retain(|(k,_)|!BASE_KEYS.contains(&k.as_str())&&(keep_layout||!LAYOUT_KEYS.contains(&k.as_str())));
 let mut out=match base.value(){Value::Obj(v)=>v,_=>Vec::new()};
 out.append(&mut entries);
 if let Some(Value::Obj(v))=layout{out.extend(v);}
 write_changed(path,&json::to_string(&Value::Obj(out)))
}
/// 원본 내용을 겹치지 않는 이름의 사본으로 남긴다.
fn keep_copy(path:&Path,bytes:&[u8])->std::io::Result<()>{
 let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0,|d|d.as_secs());
 for n in 0..1000{
  let copy=suffixed(path,&format!(".broken-{stamp}-{n}"));
  let file=std::fs::OpenOptions::new().write(true).create_new(true).open(&copy);
  if matches!(&file,Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists){continue}
  let created=file.is_ok();let written=write_synced(file,bytes);
  if written.is_err()&&created{let _=std::fs::remove_file(&copy);}
  return written
 }
 Err(std::io::Error::other("설정 사본 이름을 만들지 못했습니다"))
}
fn suffixed(path:&Path,suffix:&str)->std::path::PathBuf{let mut name=path.as_os_str().to_owned();name.push(suffix);name.into()}
fn write_synced(file:std::io::Result<std::fs::File>,bytes:&[u8])->std::io::Result<()>{
 use std::io::Write;let mut file=file?;file.write_all(bytes)?;file.sync_all()
}
/// 원자적으로 저장한다. 파일이 있는데 열지 못하면 쓰지 않고, 온전히 읽지 못하는 파일은
/// 원본 사본을 남긴 뒤에만 바꾼다.
pub fn write_changed(path:&Path,text:&str)->std::io::Result<bool>{
 let old=read_bytes(path)?;
 if old.as_deref()==Some(text.as_bytes()){return Ok(false)}
 if let Some(p)=path.parent(){std::fs::create_dir_all(p)?;}
 if let Some(old)=old.as_deref().filter(|b|!intact(b)){keep_copy(path,old)?;}
 let temp=suffixed(path,&format!(".{}.tmp",std::process::id()));
 let written=write_synced(std::fs::File::create(&temp),text.as_bytes()).and_then(|_|std::fs::rename(&temp,path));
 if written.is_err(){let _=std::fs::remove_file(&temp);}
 written.map(|_|true)
}
pub fn same_hotkey(a:&str,b:&str)->bool{match (hotkey::parse_hotkey(a),hotkey::parse_hotkey(b)){(Some(a),Some(b))=>a==b,_=>false}}
pub fn agent_hotkey(path:&Path)->String{std::fs::read_to_string(path).ok().and_then(|s|json::parse(&s)).and_then(|v|v.str("hotkey").map(String::from)).unwrap_or_else(||"Ctrl+Shift+V".into())}
/// kagent 설정의 화면 테마 선호("system"·"light"·"dark"). 파일·키가 없거나 다른 값이면 시스템 따라가기.
pub fn agent_theme(path:&Path)->ui_theme::ThemePref{std::fs::read_to_string(path).ok().and_then(|s|json::parse(&s)).and_then(|v|v.str("theme").map(ui_theme::ThemePref::parse)).unwrap_or(ui_theme::ThemePref::System)}
#[cfg(test)] mod tests{
 use super::*;
 #[test]fn defaults(){assert_eq!(Settings::parse("bad"),Settings::default());}
 #[test]fn roundtrip(){let s=Settings{hotkey:"Alt+F2".into(),tray:false,sticky:true,rect:Some([-300,10,600,400]),last_box:Some(2)};assert_eq!(Settings::parse(&json::to_string(&s.value())),s);}
 #[test]fn invalid_ranges(){let s=Settings::parse(r#"{"width":3,"height":999999,"last_box":-1}"#);assert_eq!(s.rect,None);assert_eq!(s.last_box,None);}
 #[test]fn long_hotkey(){assert_eq!(Settings::parse(&format!("{{\"hotkey\":\"{}\"}}","a".repeat(41))).hotkey,"Win+Shift+F");}
 #[test]fn disabled_hotkey(){assert_eq!(Settings::parse(r#"{"hotkey":""}"#).hotkey,"");}
 #[test]fn combinations(){assert!(same_hotkey("Shift+Ctrl+V","Ctrl+Shift+V"));assert!(!same_hotkey("",""));assert!(!same_hotkey("Win+Shift+F","Ctrl+Shift+V"));}
 #[test]fn missing_agent(){assert_eq!(agent_hotkey(&std::env::temp_dir().join("absent-kvf-settings.json")),"Ctrl+Shift+V");}
 #[test]fn file_and_unchanged(){let p=std::env::temp_dir().join(format!("kvf-settings-{}.json",std::process::id()));let s=Settings::default();assert!(s.save(&p).unwrap());assert!(!s.save(&p).unwrap());assert_eq!(Settings::load(&p),s);std::fs::remove_file(p).unwrap();}
 include!("settings_preserve_tests.rs");
 #[test]fn agent_theme_reads_kagent_settings(){
  let p=std::env::temp_dir().join(format!("kvf-agent-theme-{}.json",std::process::id()));
  assert_eq!(agent_theme(&p),ui_theme::ThemePref::System,"파일 없음");
  for (text,want) in [(r#"{"theme":"dark"}"#,ui_theme::ThemePref::Dark),(r#"{"theme":"light","hotkey":"Ctrl+Shift+V"}"#,ui_theme::ThemePref::Light),(r#"{"theme":"blue"}"#,ui_theme::ThemePref::System),(r#"{"hotkey":"Alt+V"}"#,ui_theme::ThemePref::System),("bad",ui_theme::ThemePref::System)]{std::fs::write(&p,text).unwrap();assert_eq!(agent_theme(&p),want,"{text}");}
  std::fs::remove_file(p).unwrap();
 }
}
