// SETFIX3: 읽지 못한 설정·패널 배치를 기본값으로 덮어쓰지 않는다.
fn fresh_dir(name:&str)->std::path::PathBuf{
 let dir=std::env::temp_dir().join(format!("setfix3-kvf-{name}-{}",std::process::id()));
 let _=std::fs::remove_dir_all(&dir);std::fs::create_dir_all(&dir).unwrap();dir
}
fn copies(dir:&Path)->Vec<Vec<u8>>{
 std::fs::read_dir(dir).unwrap().filter_map(Result::ok).filter(|e|e.file_name().to_string_lossy().starts_with("settings.json.broken-")).map(|e|std::fs::read(e.path()).unwrap()).collect()
}
/// 다른 프로그램이 읽기만 막고 있는 상태(쓰기는 가능)를 만든다.
fn deny_read(path:&Path)->std::fs::File{
 use std::os::windows::fs::OpenOptionsExt;
 std::fs::OpenOptions::new().read(true).share_mode(2).open(path).unwrap()
}
const USER_FILE:&str=r#"{"hotkey":"Alt+F2","tray":false,"sticky":true,"last_box":7,"x":10,"y":20,"width":700,"height":500}"#;
fn two_panels()->crate::vf_layout::Layout{
 let mut l=crate::vf_layout::Layout::for_count(2);l.panels[1].query="합성".into();l.column_splits=vec![6000,4000];l
}
#[test]fn unreadable_file_is_not_overwritten(){
 let dir=fresh_dir("locked");let p=dir.join("settings.json");std::fs::write(&p,USER_FILE).unwrap();
 let lock=deny_read(&p);
 assert!(save_window(&p,false,None,Some([0,0,600,400])).is_err());
 assert!(save_layout(&p,&two_panels()).is_err());
 assert!(Settings::default().save(&p).is_err());
 drop(lock);
 assert_eq!(std::fs::read_to_string(&p).unwrap(),USER_FILE);
 std::fs::remove_dir_all(dir).unwrap();
}
#[test]fn damaged_file_is_copied_before_replacing(){
 let cases:[&[u8];5]=[br#"{"hotkey":"Alt+F2","#,br#"{"hotkey":"Alt+F2","width":3,"height":500,"x":1,"y":1}"#,br#"{"hotkey":5}"#,br#"{"layout_version":9,"panel_count":2}"#,b"\xff\xfe"];
 for (n,damaged) in cases.into_iter().enumerate(){
  for layout in [false,true]{
   let dir=fresh_dir(&format!("damaged-{n}-{layout}"));let p=dir.join("settings.json");std::fs::write(&p,damaged).unwrap();
   if layout{save_layout(&p,&two_panels()).unwrap();}else{save_window(&p,true,None,Some([0,0,600,400])).unwrap();}
   assert_eq!(copies(&dir),vec![damaged.to_vec()],"{n} {layout}");
   save_window(&p,false,None,Some([5,5,600,400])).unwrap();
   assert_eq!(copies(&dir).len(),1,"고친 뒤에는 사본을 더 만들지 않는다 {n} {layout}");
   assert_eq!(std::fs::read_dir(&dir).unwrap().count(),2,"임시 파일이 남지 않는다");
   std::fs::remove_dir_all(dir).unwrap();
  }
 }
}
#[test]fn window_save_keeps_panel_layout(){
 let dir=fresh_dir("layout");let p=dir.join("settings.json");std::fs::write(&p,USER_FILE).unwrap();
 for count in 1..=4{
  let mut l=crate::vf_layout::Layout::for_count(count);l.panels[0].query="합성".into();
  save_layout(&p,&l).unwrap();
  save_window(&p,false,Some(9),Some([1,2,600,400])).unwrap();
  let text=std::fs::read_to_string(&p).unwrap();
  assert_eq!(crate::vf_layout::Layout::parse(&text),l,"{count}");
  let s=Settings::parse(&text);
  assert_eq!((s.hotkey.as_str(),s.tray,s.sticky,s.last_box,s.rect),("Alt+F2",false,false,Some(9),Some([1,2,600,400])));
 }
 assert!(copies(&dir).is_empty(),"정상 파일은 사본을 만들지 않는다");
 std::fs::remove_dir_all(dir).unwrap();
}
#[test]fn bom_and_missing_file_are_normal(){
 let dir=fresh_dir("bom");let p=dir.join("settings.json");
 assert!(save_window(&p,true,None,None).unwrap());
 std::fs::write(&p,format!("\u{feff}{USER_FILE}")).unwrap();
 save_window(&p,true,None,None).unwrap();
 assert_eq!(Settings::load(&p).hotkey,"Alt+F2");
 assert!(copies(&dir).is_empty());
 std::fs::remove_dir_all(dir).unwrap();
}
