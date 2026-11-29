# RTWATCH1 — 파일명 색인을 어느 PC에서나 실시간으로 (2026-11-29)

브랜치 `feature/RTWATCH1`. 커밋만 했고 푸시·태그·버전 변경·TODO.md 수정은 없다. 설치본·설치된 서비스·파이프·사용자 데이터는 건드리지 않았다.

## 1. 한 일

### (a) USN 따라가기가 멈추면 스스로 다시 만든다
- 상태 기계(`crates/kfind/src/names/refresh.rs`, `names_status.refresh.state`): `idle` → `waiting` → `rebuilding` → `idle`, 실패하면 다시 `waiting`, 서비스 멈춤은 `stopped`.
- 만드는 동안 `state` 는 `ready` 그대로이고 옛 색인으로 답한다. 그 사이의 `names_build` 는 거절한다.
- 간격: 2초에서 두 배씩, 상한 30분. 성공 뒤 10분 동안 탈이 없어야 처음 간격으로 돌아간다.
- 저널로 따라가던 드라이브의 저널이 없어지면(다시 만들어도 저널 없음) 고장으로 보고 같은 간격으로 계속 시도한다.
- 멈춤: `CancelSynchronousIo` 한 번은 "멈춤 표지를 본 직후 막히는" 순서에서 사라져 합류가 끝나지 않을 수 있었다. 스레드가 끝날 때까지 되풀이하게 바꿨다.
- 갈아 끼워도 세대 번호가 뒤로 가지 않게 했다(앞 질의 결과를 새 색인에 재사용하지 않게).
- 성공하면 `last_error` 를 지운다.

### (b) 디렉터리 순회 원천(사용자 모드·비NTFS) 감시
- `kfind/names/src/watch.rs`: ReadDirectoryChangesW + 완료 포트. `kagent/src/watch.rs` 의 방식을 따랐으나 재사용하지 않았다. 그쪽은 프로세스당 하나인 전역 감시기이고 알림을 해시맵에 모아 순서가 사라져 이름 바꾸기 짝을 잃는다. kagent 는 고치지 않았다.
- `kfind/names/src/live.rs`: 알림이 가리키는 경로를 디스크에서 다시 확인해 색인에 반영한다. 같은 폴더 안 이름 바꾸기는 번호를 지켜 옮긴다(하위 재순회 없음).
- 감시를 **순회 전에** 걸어 순회 중 변경을 놓치지 않는다.
- 알림은 300ms 조용하거나 1초가 지나면 묶어 처리한다.
- 넘침: 그 루트만 다시 대조한다(2초에서 두 배, 상한 5분). 뿌리 하나에 알림 5만 개 넘게 쌓여도 같게 처리한다.
- 감시 불가·감시 중 고장: `volumes[].note` 에 `watch unavailable: …`, 5초부터 상한 30분 간격으로 다시 걸고 성공하면 다시 대조한다. 뿌리가 지워지면 항목을 비운다.
- 한글 이름, 260자 넘는 경로, 자기 조상을 가리키는 정션(들어가지 않음), 8.3 짧은 이름 알림(실제 이름으로 해석, 못 하면 다시 대조)을 다룬다.
- `names_status.volumes[]` 에 `live`(`usn`/`watch`/`none`), `live_state`, `live_error`, `rescans` 를 더했다. `features` 에 `live_refresh` 추가. 기존 필드는 그대로다.

### (c) USN 변경분의 크기
- 넣었다. USN 기록에는 크기가 없어 바뀐 **파일만** 참조 번호로 열어(`OpenFileById`, 속성 읽기 권한만) 크기·고친 시각을 읽는다. 폴더·지우기는 열지 않고, 한 묶음의 같은 파일은 한 번만 연다. 색인 잠금 밖에서 읽는다.
- 비용: release 에서 **101µs/회**(관리자 권한 없이 폴더 핸들을 힌트로, 같은 파일 5,000회). 초당 변경 100건이면 코어의 약 1%, 1,000건이면 약 10%다(곱셈 추정, 실측 아님).
- 처음 MFT 열거 항목의 크기는 여전히 모른다(바뀐 항목만 채움).

## 2. 측정 (release, 합성 빈 파일, 임시 NTFS 폴더, 각 1회)

| 항목 | 기존 20,000개 | 기존 100,000개 |
|---|---|---|
| 색인 만들기 | 107ms | 1,266ms |
| 색인+감시 private 메모리 증가 | 5.3 MiB | 18.4 MiB |
| 가만히 5초 CPU(프로세스) | 15.6ms | 125ms |
| 5,000개 복사: 파일 조작 / 전부 반영 | 9,563 / 9,923ms | 12,832 / 13,088ms |
| 복사 끝난 뒤 지연 | 360ms | 256ms |
| 복사 중 조작 스레드 밖 CPU | 2,297ms | 2,641ms |
| 5,000개 든 폴더 이름 바꾸기 반영 | 325ms | 321ms |
| 5,000개 지우기: 파일 조작 / 전부 반영 | 3,164 / 3,516ms | 3,465 / 3,947ms |
| 지우기 중 조작 스레드 밖 CPU | 1,469ms | 1,734ms |
| 복사 뒤 private | 11.5 MiB | 27.7 MiB |
| 전 과정 최대 commit / 최대 working set | 15.7 / 18.0 MiB | 56.1 / 51.0 MiB |
| 넘침으로 인한 재대조 | 0회 | 0회 |

- 작은 변경(만들기·크기·이름 바꾸기·지우기)의 반영 시간은 시험(debug)에서 310~333ms.
- "조작 스레드 밖 CPU"는 감시·반영에 조작 뒤 확인 질의의 병렬 스레드가 섞인 값이다. 복사 동안 코어 하나의 약 20% 수준.
- 첫 측정은 복사 중 20ms 마다 한 질의의 CPU 가 섞여(3,547ms) 측정 도구를 고쳐 다시 쟀다.
- 100,000개의 가만히 CPU 125ms 는 원인을 확인하지 않았다(만들기 직후 측정).
- 재현: `RTWATCH_BASE=20000 cargo test --release --test names_live measure_bulk_copy -- --ignored --nocapture`

## 3. 시험

- 새 통합 시험 `crates/kfind/tests/names_live.rs` 3개: 수정 전 소스에서 **3개 모두 실패**, 수정 후 모두 통과.
- 새 단위 시험: 간격 제한, 고장 → 재생성(옛 색인 응답), 반복 실패 간격, 대기 중 멈춤, 늦게 막히는 읽기 취소, 넘침 → 간격 제한 재대조, USN 크기 반영, 감시기·경로 표·번호 재사용, 참조 번호로 크기 읽기. 새 API 를 쓰므로 수정 전에는 컴파일되지 않는다.
- 되풀이: `names_live` 와 `names::` 단위 시험을 8번 연속 실행해 8번 모두 통과.
- 기존 시험은 고치지 않았다. `crates/kfind/Cargo.toml` 의 dev-dependencies 에 측정용 `windows-sys` 기능만 더했다.
- 환경: `DOCFIT_FORBID_REAL_DATA=1`, 가짜 `USERPROFILE`, OneDrive 변수 제거. python·kagent 시험은 `LOCALAPPDATA`·`APPDATA` 도 가짜 위치.
- kagent 의 `autostart_registration_uses_and_removes_only_a_temporary_run_value` 1개는 **실행하지 않았다**(실제 HKCU Run 키에 임시 값을 쓴다). 이번에 kagent 는 바꾸지 않았다.
- python: 색인·검색 관련 모듈 226건 실행, 실패 0, 제외 14.

## 4. 미확인

- **실제 USN**(관리자 권한 없음): 저널 잘림 → 자동 재생성, 볼륨 핸들을 힌트로 한 크기 읽기, 실제 막힌 USN 읽기의 멈춤. 재생성은 고장 보고를 주입해 시험했다.
- 실제 비NTFS 드라이브(exFAT·FAT32)와 네트워크 공유에서의 감시.
- 실제 알림 넘침(5,000개 복사에서는 일어나지 않았다). 넘침 처리는 주입해 시험했다. 큰 드라이브의 재대조 시간·메모리도 재지 않았다.
- 설치 서비스·패키지 빌드에서의 동작.

## 5. 남은 한계

- 재생성은 색인 전체(모든 볼륨)를 다시 만든다. 그동안 옛 것과 새 것이 함께 메모리에 있다.
- 처음부터 저널이 없는 NTFS 는 여전히 갱신하지 않는다(`note: no USN journal`). 첫 만들기 자체가 실패(`failed`)한 경우도 자동 재시도하지 않는다.
- 감시 뿌리 **자체**의 이름 바꾸기는 알림이 없어 알아채지 못한다. 감시 중에는 뿌리의 상위 폴더 이름 바꾸기를 Windows 가 막을 수 있다.
- 순회 원천은 경로 표(폴더별 자식 이름)를 메모리에 더 든다. 따로 재지 않았고 위 표의 "색인+감시"에 포함돼 있다.
- 재대조는 그 루트 전체의 변경 목록을 한 번에 만든 뒤 반영한다(항목 수에 비례한 임시 메모리).
- 재분석 지점 폴더는 전처럼 이름만 넣고 들어가지 않는다.
- `names_list` 쪽 넘김 도중에 자동 재생성이 색인을 갈아 끼우면 항목이 빠지거나 겹칠 수 있다(전에도 `compact` 때 같았다).

## 부록: 시험 결과 줄 전체

### 수정 전 kfind-names

```
test result: ok. 14 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s
test result: ok. 7 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 5 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 29.77s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.45s
test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### 수정 전 kfind

```
test result: ok. 47 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.87s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.09s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.99s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.20s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.41s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### 수정 전 새 통합 시험(최종 시험 파일)

```
test result: FAILED. 0 passed; 3 failed; 1 ignored; 0 measured; 0 filtered out; finished in 5.05s
```

### 수정 후 kfind-names

```
test result: ok. 22 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.44s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.12s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.19s
test result: ok. 7 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.08s
test result: ok. 5 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 50.52s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.24s
test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### 수정 후 kfind

```
test result: ok. 54 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out; finished in 2.10s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 3 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out; finished in 5.67s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.09s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.04s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.32s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.41s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### 수정 후 ktm

```
test result: ok. 283 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out; finished in 1.61s
test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 4.21s
test result: ok. 5 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 5.86s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s
test result: ok. 7 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 3.87s
test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.18s
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 4.35s
test result: ok. 6 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### 수정 후 kagent

```
test result: ok. 16 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.02s
test result: ok. 159 passed; 0 failed; 2 ignored; 0 measured; 1 filtered out; finished in 11.96s
test result: ok. 7 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.07s
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### python 1차

```
Ran 160 tests in 5.700s
OK (skipped=11)
```

### python 2차

```
Ran 66 tests in 8.335s
OK (skipped=3)
```
