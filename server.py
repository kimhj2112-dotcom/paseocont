"""paseocont — 폰에서 Tailscale로 여러 컴퓨터의 Paseo를 한눈에 보고 명령을 내리는 사이트.

- Tailscale에 붙은 컴퓨터마다 IP · 연결 상태를 보여 준다 (`tailscale status --json`).
- 각 컴퓨터의 Paseo 데몬에 붙어(이 PC는 로컬, 다른 PC는 `<Tailscale IP>:6767`)
  프로젝트 · 워크스페이스 · 에이전트 상태를 가져온다.
- 프로젝트 이름으로 옵시디언 볼트의 `1. Project/<이름>/`을 찾아 카드(목적) · 할 일 · 진행 기록을 붙인다.
- 폰에서 프로젝트에 새 에이전트를 열거나(`paseo run`), 기존 에이전트에 말을 보내거나(`paseo send`),
  멈출(`paseo stop`) 수 있다.

켜기:  python server.py            → http://127.0.0.1:8860
폰:    https://<이 PC 이름>.<tailnet>.ts.net:8860  (tailscale serve --bg --https=8860 http://127.0.0.1:8860)

표준 라이브러리만 쓴다. 서버는 127.0.0.1에만 열리고, 폰은 Tailscale(tailnet 안에서만)로만 들어온다.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

WINDOWS = os.name == "nt"
HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
HOME = Path.home()
PORT = int(os.environ.get("PASEOCONT_PORT", "8860"))
PASEO_PORT = 6767
AGENT_LABEL = "source=paseocont"


def default_vault():
    if os.environ.get("PASEOCONT_VAULT"):
        return Path(os.environ["PASEOCONT_VAULT"])
    if WINDOWS:
        return Path("G:/내 드라이브/ObsidianVault")
    return HOME / "ObsidianVault"


VAULT = default_vault()
VAULT_PROJECTS = VAULT / "1. Project"
VAULT_ARCHIVES = VAULT / "4. Archives"


# ---------------------------------------------------------------- 설정 파일
def load_config():
    """machines.json(저장소) 위에 machines.local.json(이 PC에만, git 제외)을 덮는다.

    {"machines": {"<tailscale 이름(소문자)>": {"paseo": "100.x.y.z:6767", "label": "보이는 이름", "hidden": false}},
     "extra": [{"name": "친구 PC", "paseo": "wss://friend.tailnet.ts.net:6767"}]}
    """
    cfg = {"machines": {}, "extra": [], "vault": {}}
    for name in ("machines.json", "machines.local.json"):
        p = HERE / name
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"{name} 읽기 실패: {e}")
                continue
            for k, v in (data.get("machines") or {}).items():
                cfg["machines"].setdefault(k.lower(), {}).update(v)
            cfg["extra"] += data.get("extra") or []
            cfg["vault"].update(data.get("vault") or {})
    return cfg


# ---------------------------------------------------------------- 명령 실행
def find_tailscale():
    exe = shutil.which("tailscale")
    if exe:
        return exe
    if WINDOWS:
        p = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale" / "tailscale.exe"
        if p.exists():
            return str(p)
    return None


def find_paseo():
    """윈도우의 paseo.cmd는 줄바꿈 · 한글 인자를 망가뜨려서 node로 스크립트를 직접 부른다."""
    node = shutil.which("node")
    script = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@getpaseo" / "cli" / "bin" / "paseo"
    if WINDOWS and node and script.exists():
        return [node, "--disable-warning=DEP0040", str(script)]
    exe = shutil.which("paseo") or str(HOME / ".local" / "bin" / "paseo")
    return [exe] if Path(exe).exists() or shutil.which(exe) else None


def run(cmd, timeout=20):
    # 이 서버가 Paseo 에이전트 터미널 안에서 켜졌어도 그 에이전트에 붙지 않게 한다
    env = {k: v for k, v in os.environ.items()
           if k not in ("PASEO_AGENT_ID", "PASEO_WORKSPACE_ID", "PASEO_AGENT_CWD")}
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, env=env,
                       creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
    return r.returncode, r.stdout, r.stderr


def paseo(args, host=None, timeout=20, as_json=True):
    base = find_paseo()
    if not base:
        raise RuntimeError("Paseo CLI가 없어요 (npm install -g @getpaseo/cli)")
    cmd = base + args + (["--json"] if as_json else []) + (["--host", host] if host else [])
    code, out, err = run(cmd, timeout)
    if as_json:
        try:
            data = json.loads(out) if out.strip() else None
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and "error" in data:
            raise RuntimeError(data["error"].get("message", "paseo 오류")[:300])
        if code != 0 and data is None:
            raise RuntimeError((err or out).strip()[-300:] or "paseo 실행 실패")
        return data
    if code != 0:
        raise RuntimeError((err or out).strip()[-300:] or "paseo 실행 실패")
    return out


# ---------------------------------------------------------------- 캐시
_cache = {}
_cache_lock = threading.Lock()


def cached(key, seconds, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < seconds:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def forget(prefix):
    with _cache_lock:
        for k in [k for k in _cache if k.startswith(prefix)]:
            del _cache[k]


# ---------------------------------------------------------------- Tailscale
def tcp_open(ip, port, timeout=1.5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def tailscale_machines():
    """Tailscale 노드 목록 + 각 노드의 Paseo 접속 주소."""
    exe = find_tailscale()
    cfg = load_config()
    machines = []
    if exe:
        code, out, err = run([exe, "status", "--json"], 10)
        if code == 0:
            d = json.loads(out)
            nodes = [(d["Self"], True)] + [(p, False) for p in (d.get("Peer") or {}).values()]
            for node, is_self in nodes:
                host = (node.get("HostName") or "").strip()
                dns = (node.get("DNSName") or "").rstrip(".")
                key = (dns.split(".")[0] if dns else host).lower()
                ips = node.get("TailscaleIPs") or []
                over = cfg["machines"].get(key, {})
                if over.get("hidden"):
                    continue
                os_name = (node.get("OS") or "").lower()
                is_pc = os_name in ("linux", "windows", "macos", "darwin", "freebsd")
                paseo_host = over.get("paseo")
                if not paseo_host:
                    paseo_host = "local" if is_self else (f"{ips[0]}:{PASEO_PORT}" if ips and is_pc else None)
                machines.append({
                    "key": key,
                    "name": over.get("label") or host or key,
                    "dns": dns,
                    "ip": ips[0] if ips else "",
                    "ips": ips,
                    "os": os_name,
                    "self": is_self,
                    "online": bool(node.get("Online")) or is_self,
                    "active": bool(node.get("Active")),
                    "relay": node.get("Relay") or "",
                    "direct": node.get("CurAddr") or "",
                    "lastSeen": node.get("LastSeen") if not is_self else None,
                    "rx": node.get("RxBytes", 0),
                    "tx": node.get("TxBytes", 0),
                    "user": (d.get("User") or {}).get(str(node.get("UserID")), {}).get("LoginName", ""),
                    "paseoHost": paseo_host,
                    "source": "tailscale",
                })
    for i, ex in enumerate(cfg["extra"]):
        machines.append({
            "key": f"extra-{i}", "name": ex.get("name", f"추가 {i + 1}"), "dns": "", "ip": ex.get("ip", ""),
            "ips": [], "os": ex.get("os", ""), "self": False, "online": True, "active": False, "relay": "",
            "direct": "", "lastSeen": None, "rx": 0, "tx": 0, "user": ex.get("user", ""),
            "paseoHost": ex.get("paseo"), "source": "config",
        })
    return machines


def machine_by_key(key):
    for m in cached("ts", 10, tailscale_machines):
        if m["key"] == key:
            return m
    raise KeyError(f"컴퓨터 {key}를 찾지 못했어요")


def host_arg(m):
    h = m.get("paseoHost")
    if not h:
        raise RuntimeError("이 기기에는 Paseo가 없어요")
    return None if h == "local" else h


def paseo_reachable(m):
    h = m.get("paseoHost")
    if not h:
        return {"state": "none", "msg": "Paseo 없음 (폰 · 태블릿)"}
    if h != "local" and not m["online"]:
        return {"state": "offline", "msg": "Tailscale 꺼짐"}
    if h != "local" and re.fullmatch(r"[\d.]+:\d+", h):
        ip, port = h.split(":")
        if not tcp_open(ip, int(port)):
            return {"state": "down", "msg": f"{h}에 Paseo가 안 열려 있어요"}
    return {"state": "ok", "msg": ""}


# ---------------------------------------------------------------- 볼트
_card_index = {}


def vault_folder_for(name, path=""):
    """프로젝트 이름(또는 폴더 이름)과 같은 볼트 프로젝트 폴더. 없으면 카드 본문에 그 이름이 적힌 폴더."""
    if not VAULT_PROJECTS.is_dir():
        return None
    candidates = {name.lower()}
    if path:
        candidates.add(re.split(r"[\\/]", path.rstrip("\\/"))[-1].lower())
    folders = [p for p in VAULT_PROJECTS.iterdir() if p.is_dir()]
    if VAULT_ARCHIVES.is_dir():  # 끝났거나 멈춘 프로젝트도 찾는다 (뒤에)
        folders += [p for p in VAULT_ARCHIVES.iterdir() if p.is_dir()]
    for f in folders:
        if f.name.lower() in candidates:
            return f
    # machines.json의 "vault" 별칭 (예: whatareaidoing → 프로젝트 대시보드)
    aliases = {k.lower(): v for k, v in (load_config().get("vault") or {}).items()}
    for c in candidates:
        if c in aliases and (VAULT_PROJECTS / aliases[c]).is_dir():
            return VAULT_PROJECTS / aliases[c]
    # 카드의 「코드」 줄에 그 폴더 · Paseo 프로젝트 · GitHub 저장소 이름이 적힌 폴더
    names = "|".join(re.escape(c) for c in candidates)
    pat = re.compile(r"(Paseo 프로젝트 `|[~\\/]|github `?[\w.-]+/)(" + names + r")(?![\w.-])", re.I)
    for f in folders:
        card = f / "_카드.md"
        if not card.exists():
            continue
        key = (str(card), card.stat().st_mtime)
        lines = _card_index.get(key)
        if lines is None:
            text = card.read_text(encoding="utf-8", errors="replace")
            lines = [l for l in text.splitlines() if re.match(r"^- \*\*[^*]*코드\*\* —", l)]
            _card_index[key] = lines
        if any(pat.search(l) for l in lines):
            return f
    return None


def parse_card(text):
    lines = text.splitlines()
    title = next((l.lstrip("# ").strip() for l in lines if l.startswith("# ")), "")
    purpose = ""
    for l in lines:
        s = l.strip()
        if s and not s.startswith(("#", "-", "|", ">", "!")):
            purpose = s
            break
    fields = {}
    for m in re.finditer(r"^- \*\*(.+?)\*\* — (.+)$", text, re.M):
        fields[m.group(1).strip()] = m.group(2).strip()
    return {"title": title, "purpose": purpose, "fields": fields}


def vault_info(folder, detail=False):
    if not folder:
        return None
    info = {"folder": folder.name, "path": str(folder.relative_to(VAULT)).replace("\\", "/"),
            "archived": folder.parent == VAULT_ARCHIVES}
    card = folder / "_카드.md"
    if card.exists():
        text = card.read_text(encoding="utf-8", errors="replace")
        info["card"] = parse_card(text)
        if detail:
            info["cardText"] = text[:6000]
    todo = folder / "할 일.md"
    if todo.exists():
        t = todo.read_text(encoding="utf-8", errors="replace")
        done = re.findall(r"^\s*- \[[xX]\] (.+)$", t, re.M)
        open_ = re.findall(r"^\s*- \[ \] (.+)$", t, re.M)
        info["todo"] = {"done": len(done), "open": len(open_), "openItems": open_[:8 if detail else 3]}
    logs = sorted(folder.glob("진행 기록*.md"))
    if logs:
        last = logs[-1]
        info["lastLog"] = {"name": last.stem, "date": (re.findall(r"\d{4}-\d{2}-\d{2}", last.name) or [""])[0]}
        if detail:
            info["lastLog"]["text"] = last.read_text(encoding="utf-8", errors="replace")[:4000]
    info["notes"] = len(list(folder.glob("*.md")))
    return info


# ---------------------------------------------------------------- 코드 구조 (이 PC에서 보이는 것만)
STACK_HINTS = [
    ("package.json", "Node"), ("requirements.txt", "Python"), ("pyproject.toml", "Python"),
    ("server.py", "Python 서버"), ("app.py", "Python 앱"), ("index.html", "HTML"),
    ("vite.config.js", "Vite"), ("vite.config.ts", "Vite"), ("Cargo.toml", "Rust"), ("go.mod", "Go"),
]


def local_copy(path, name):
    """프로젝트 폴더가 이 PC에 있으면 그 경로 (다른 PC 프로젝트면 같은 이름의 ~/<name>)."""
    p = Path(path)
    if path and p.is_dir():
        return p
    q = HOME / name
    return q if name and q.is_dir() else None


def code_structure(path, name):
    p = local_copy(path, name)
    if not p:
        return None
    entries = []
    try:
        for e in sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
            if e.name.startswith(".") or e.name in ("node_modules", "__pycache__", ".venv", "venv", "logs"):
                continue
            entries.append(e.name + ("/" if e.is_dir() else ""))
    except OSError:
        pass
    names = set(n.rstrip("/") for n in entries)
    stack = sorted({label for f, label in STACK_HINTS if f in names})
    git = {}
    if (p / ".git").exists():
        code, out, _ = run(["git", "-C", str(p), "log", "-5", "--format=%h\t%cr\t%s"], 10)
        git["commits"] = [dict(zip(("hash", "when", "msg"), l.split("\t", 2))) for l in out.splitlines()] if code == 0 else []
        code, out, _ = run(["git", "-C", str(p), "status", "--porcelain", "-b"], 10)
        if code == 0:
            lines = out.splitlines()
            git["branch"] = lines[0][3:] if lines else ""
            git["dirty"] = len(lines) - 1
    readme = next((p / n for n in ("README.md", "readme.md", "CLAUDE.md") if (p / n).exists()), None)
    summary = ""
    if readme:
        for l in readme.read_text(encoding="utf-8", errors="replace").splitlines():
            s = l.strip()
            if s and not s.startswith(("#", "!", "<", "[", "|", "```")):
                summary = s[:240]
                break
    return {"where": str(p), "same": str(p) == str(Path(path)), "entries": entries[:60],
            "stack": stack, "git": git, "readme": summary}


# ---------------------------------------------------------------- Paseo 데이터 묶기
def basename(path):
    return re.split(r"[\\/]", (path or "").rstrip("\\/"))[-1]


def norm(path):
    return (path or "").replace("\\", "/").rstrip("/").lower()


def expand(cwd, m):
    cwd = cwd or ""
    return str(HOME) + cwd[1:] if m["self"] and cwd.startswith("~") else cwd


def machine_snapshot(m):
    """한 컴퓨터의 Paseo 프로젝트 · 워크스페이스 · 에이전트를 프로젝트별로 묶는다."""
    reach = paseo_reachable(m)
    snap = {"machine": m["key"], "paseo": reach, "projects": [], "agents": [], "error": ""}
    if reach["state"] != "ok":
        return snap
    host = host_arg(m)
    try:
        with ThreadPoolExecutor(3) as ex:
            fp = ex.submit(paseo, ["project", "ls"], host)
            fw = ex.submit(paseo, ["workspace", "ls"], host)
            fa = ex.submit(paseo, ["ls"], host)
            projects, workspaces, agents = fp.result() or [], fw.result() or [], fa.result() or []
    except Exception as e:
        snap["error"] = str(e)
        snap["paseo"] = {"state": "down", "msg": str(e)[:200]}
        return snap

    ws_by_id = {w["workspaceId"]: w for w in workspaces}
    out = []
    for p in projects:
        if p.get("kind") == "non_git" and "scratch-" in p.get("name", ""):
            continue  # Claude 앱이 만든 임시 폴더
        pp = norm(p.get("path"))
        ws = [w for w in workspaces
              if (norm(w.get("cwd")) == pp or norm(w.get("cwd")).startswith(pp + "/"))
              or (not w.get("cwd") and w.get("project") == p["name"])]
        ws_ids = {w["workspaceId"] for w in ws}
        ag = [a for a in agents if a.get("workspaceId") in ws_ids
              or (not a.get("workspaceId") and norm(expand(a.get("cwd"), m)) == pp)]
        statuses = [w.get("status") for w in ws]
        running = sum(1 for a in ag if a.get("status") == "running")
        attention = sum(1 for a in ag if a.get("waitingOn")) + statuses.count("attention")
        last = max([a.get("updatedAt") or "" for a in ag] or [""])
        out.append({
            "id": p["projectId"], "name": p["name"], "path": p.get("path", ""), "kind": p.get("kind"),
            "workspaces": len(ws), "agents": len(ag), "agentIds": [a["id"] for a in ag], "running": running, "attention": attention,
            "lastActivity": last,
            "state": "attention" if attention else "running" if running or "running" in statuses else
                     "idle" if ag else "quiet",
            "vault": vault_info(vault_folder_for(p["name"], p.get("path", ""))),
        })
    order = {"attention": 0, "running": 1, "idle": 2, "quiet": 3}
    out.sort(key=lambda x: x["lastActivity"], reverse=True)  # 최근 것 먼저 (안정 정렬)
    out.sort(key=lambda x: order[x["state"]])
    snap["projects"] = out
    snap["agents"] = [{
        "id": a["id"], "shortId": a.get("shortId"), "name": a.get("name"), "status": a.get("status"),
        "cwd": a.get("cwd"), "updatedAt": a.get("updatedAt"), "provider": a.get("provider"),
        "waitingOn": a.get("waitingOn", 0), "workspaceId": a.get("workspaceId"),
        "project": (ws_by_id.get(a.get("workspaceId")) or {}).get("project") or basename(a.get("cwd")),
    } for a in agents]
    return snap


def overview():
    machines = cached("ts", 10, tailscale_machines)
    with ThreadPoolExecutor(max(1, len(machines))) as ex:
        snaps = list(ex.map(lambda m: cached(f"snap:{m['key']}", 20, lambda: machine_snapshot(m)), machines))
    for m, s in zip(machines, snaps):
        m["paseo"] = s["paseo"]
        m["projectCount"] = len(s["projects"])
        m["running"] = sum(p["running"] for p in s["projects"])
        m["attention"] = sum(p["attention"] for p in s["projects"])
        m["agentCount"] = len(s["agents"])
    return {"machines": machines, "snapshots": {m["key"]: s for m, s in zip(machines, snaps)},
            "vault": str(VAULT), "vaultFound": VAULT_PROJECTS.is_dir(), "at": time.strftime("%Y-%m-%d %H:%M:%S")}


def project_detail(key, project_id):
    m = machine_by_key(key)
    snap = cached(f"snap:{key}", 20, lambda: machine_snapshot(m))
    p = next((x for x in snap["projects"] if x["id"] == project_id), None)
    if not p:
        raise KeyError("프로젝트를 찾지 못했어요")
    agents = [a for a in snap["agents"] if a["id"] in set(p.get("agentIds", []))]
    agents.sort(key=lambda a: a.get("updatedAt") or "", reverse=True)
    folder = vault_folder_for(p["name"], p["path"])
    return {**p, "machineName": m["name"], "machineSelf": m["self"], "vault": vault_info(folder, detail=True),
            "code": code_structure(p["path"], p["name"]), "agentList": agents}


# ---------------------------------------------------------------- 명령
def send_command(body):
    m = machine_by_key(body.get("machine", ""))
    host = host_arg(m)
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("보낼 말을 적어 주세요")
    agent = body.get("agentId")
    if agent:
        # 사람이 보내면 기본은 하던 일을 끊는다(interrupt) — 끊지 않고 차례를 기다리게 한다
        paseo(["send", "--no-wait", "--behavior", "queue", agent, prompt], host, timeout=40, as_json=False)
        result = {"ok": True, "agentId": agent, "msg": "에이전트에 보냈어요"}
    else:
        cwd = body.get("cwd") or ""
        if not cwd:
            raise ValueError("어느 프로젝트에서 열지 모르겠어요")
        title = body.get("title") or f"paseocont · {basename(cwd)}"
        provider = body.get("provider") or "claude"
        mode = body.get("mode") or "default"
        if mode not in ("default", "plan", "acceptEdits"):
            raise ValueError("모드는 default · plan · acceptEdits 중 하나예요")
        data = paseo(["run", "--no-wait", "--provider", provider, "--mode", mode, "--cwd", cwd,
                      "--title", title, "--label", AGENT_LABEL, prompt], host, timeout=90)
        aid = (data.get("id") or data.get("agentId")) if isinstance(data, dict) else None
        result = {"ok": True, "agentId": aid, "msg": "새 에이전트를 열었어요 — Paseo 앱에서 이어 볼 수 있어요"}
    forget(f"snap:{m['key']}")
    return result


def stop_agent(body):
    m = machine_by_key(body.get("machine", ""))
    paseo(["stop", body["agentId"]], host_arg(m), timeout=30, as_json=False)
    forget(f"snap:{m['key']}")
    return {"ok": True, "msg": "멈췄어요"}


def agent_logs(key, agent_id):
    m = machine_by_key(key)
    text = paseo(["logs", agent_id, "--tail", "30"], host_arg(m), timeout=30, as_json=False)
    return {"text": text[-8000:]}


def ping(key):
    m = machine_by_key(key)
    exe = find_tailscale()
    if not exe or not m["ip"]:
        return {"text": "핑할 수 없어요"}
    code, out, err = run([exe, "ping", "-c", "3", "--timeout", "3s", m["ip"]], 15)
    return {"text": (out or err).strip()}


# ---------------------------------------------------------------- HTTP
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml",
         ".json": "application/json; charset=utf-8", ".png": "image/png", ".webmanifest": "application/manifest+json"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if "/api/" in self.path and self.command == "POST":
            sys.stdout.write("%s %s\n" % (self.command, self.path))

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def api(self, fn, *args):
        try:
            self.send(200, fn(*args))
        except KeyError as e:
            self.send(404, {"error": str(e).strip("'\"")})
        except ValueError as e:
            self.send(400, {"error": str(e)})
        except subprocess.TimeoutExpired:
            self.send(504, {"error": "시간이 너무 걸려요 (Paseo 응답 없음)"})
        except Exception as e:
            self.send(500, {"error": str(e)[:400]})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/overview":
            if q.get("fresh"):
                forget("")
            return self.api(overview)
        if u.path == "/api/project":
            return self.api(project_detail, q.get("machine", ""), q.get("id", ""))
        if u.path == "/api/logs":
            return self.api(agent_logs, q.get("machine", ""), q.get("id", ""))
        if u.path == "/api/ping":
            return self.api(ping, q.get("machine", ""))
        rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
        f = (STATIC / rel).resolve()
        if STATIC.resolve() in f.parents and f.is_file():
            return self.send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))
        self.send(404, {"error": "없는 주소"})

    def do_POST(self):
        # 다른 사이트가 몰래 보내는 요청을 막는다 — 이 사이트의 app.js만 이 머리글을 붙인다
        if self.headers.get("X-Paseocont") != "1":
            return self.send(403, {"error": "허용되지 않은 요청"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.send(400, {"error": "JSON이 아니에요"})
        if self.path == "/api/command":
            return self.api(send_command, body)
        if self.path == "/api/stop":
            return self.api(stop_agent, body)
        self.send(404, {"error": "없는 주소"})


def main():
    bind = os.environ.get("PASEOCONT_BIND", "127.0.0.1")
    srv = ThreadingHTTPServer((bind, PORT), Handler)
    print(f"paseocont → http://127.0.0.1:{PORT}  (볼트: {VAULT}{'' if VAULT_PROJECTS.is_dir() else ' — 못 찾음'})")
    if "--no-browser" not in sys.argv and "--open" in sys.argv:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
