# paseocont

폰에서 Tailscale로 내 컴퓨터(또는 Tailscale에 붙은 다른 사람 컴퓨터)들의 **연결 상태**와
**Paseo 프로젝트 상태**를 한눈에 보고, 프로젝트마다 Paseo 에이전트에 **명령을 보내는** 사이트.
프로젝트는 옵시디언 볼트 `1. Project/<이름>/`의 카드(목적) · 할 일 · 진행 기록과 이어서 보여 준다.

HTML · CSS · JavaScript + 파이썬(표준 라이브러리만). 설치할 것 없음.

## 켜기

| PC | 명령 | 주소 |
|---|---|---|
| 리눅스 | `./start.sh` | http://127.0.0.1:8850 |
| 윈도우 | `start.cmd` 더블클릭 | http://127.0.0.1:8850 |
| 폰 | (PC에서 한 번) `tailscale serve --bg --https=8850 http://127.0.0.1:8850` | https://rea.tail2e5475.ts.net:8850 |

`whatareaidoing/start_all.py`에도 들어 있어서 「모두 켜기」로 같이 켜진다.
서버는 127.0.0.1에만 열리고, 폰은 Tailscale(tailnet 안에서만)으로만 들어온다.

## 무엇을 보여 주나

- **컴퓨터** — `tailscale status --json`: 이름 · Tailscale IP(누르면 복사) · 온라인 · 직접/릴레이 연결 · 주고받은 양 · 핑.
- **Paseo 연결** — 이 PC는 로컬 데몬, 다른 PC는 `<Tailscale IP>:6767`로 `paseo` CLI를 부른다
  (`project ls` · `workspace ls` · `ls`). 폰 · 태블릿은 Paseo 없음으로 표시.
- **프로젝트** — Paseo 프로젝트마다 상태(확인 필요 · 실행 중 · 쉬는 중 · 에이전트 없음), 에이전트 수, 마지막 활동.
  - 볼트: 같은 이름 폴더 → `machines.json`의 `vault` 별칭 → 카드 「코드」 줄에 적힌 경로/저장소 순으로 찾는다. `4. Archives/`도 본다.
  - 구조: 이 서버 PC에 그 폴더(또는 같은 이름의 `~/<이름>`)가 있으면 파일 목록 · 쓰는 기술 · README 첫 줄 · git 브랜치 · 최근 커밋.
- **명령** — 프로젝트 화면에서
  - 새 에이전트 열기 (`paseo run --provider claude --mode <default|plan|acceptEdits> --cwd <프로젝트>`)
  - 기존 대화에 보내기 (`paseo send --behavior queue` — 하던 일을 끊지 않고 차례를 기다림)
  - 멈추기 (`paseo stop`), 최근 기록 보기 (`paseo logs --tail 30`)
  - 허가 요청 · 긴 대화는 Paseo 앱(PC · 폰)에서 이어 본다.
- 주소 끝에 `#p=<컴퓨터>:<프로젝트 id>`를 붙이면 그 프로젝트가 바로 열린다 (폰 즐겨찾기).

## 컴퓨터 더하기 (다른 사람 컴퓨터)

1. 그 컴퓨터를 내 tailnet에 넣는다 (Tailscale 관리 화면에서 기기 공유 또는 초대 — 무료 플랜 안에서).
2. 그 컴퓨터의 Paseo 데몬이 Tailscale IP에서 들리게 한다 (`~/.paseo/config.json`의 `daemon.listen`을
   `0.0.0.0:6767` 등으로, 또는 그 PC에서 `tailscale serve --bg --https=6767 http://127.0.0.1:6767` 후 `wss://` 주소 사용).
3. 저절로 보이지 않으면 `machines.local.json`(이 PC에만, git 제외)에 적는다:

```json
{
  "machines": { "friend-pc": { "label": "친구 PC", "paseo": "wss://friend-pc.tailnet.ts.net:6767" } },
  "extra": [ { "name": "다른 tailnet PC", "paseo": "100.x.y.z:6767" } ],
  "vault": { "paseo-프로젝트-이름": "볼트 폴더 이름" }
}
```

⚠️ Paseo 데몬을 연다는 것은 그 PC에서 에이전트를 돌릴 수 있게 한다는 뜻이다. 믿는 tailnet 안에서만 연다.

## PC마다 다른 값

- 볼트: 윈도우 `G:\내 드라이브\ObsidianVault`, 리눅스 `~/ObsidianVault` (`PASEOCONT_VAULT`로 바꿈)
- 포트 `PASEOCONT_PORT` (기본 8850), 묶는 주소 `PASEOCONT_BIND` (기본 127.0.0.1)
- 윈도우는 `paseo.cmd` 대신 node로 Paseo 스크립트를 직접 부른다 (한글 · 줄바꿈 인자 깨짐 방지).

## 파일

- `server.py` — API 서버 (`/api/overview` · `/api/project` · `/api/logs` · `/api/ping` · POST `/api/command` · `/api/stop`)
- `static/` — `index.html` · `style.css` · `app.js` (폰 우선 화면, 홈 화면에 추가 가능)
- `machines.json` — 공통 설정 (별칭 등). `machines.local.json` — 이 PC에만.
