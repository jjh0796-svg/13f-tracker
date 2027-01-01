# -*- coding: utf-8 -*-
"""
안녕하재 증시데이터 — 대화형 조회봇 (오라클 서버 상주)

명령:
  /13f 버크셔        — 펀드명 일부로 최근 분기 13F 요약 조회
  /펀드목록          — 조회 가능한 펀드 12곳
  /수출             — 최신 수출입 잠정치 메시지 재조회 (trade-pulse 실행, ~15초)
  /회사 리벨리온     — 비상장사 투자·기관 보유·상장 준비, 상장사 메자닌 (~/secondary/scripts/deal_board.py)
  /도움말

- 데이터: 서버의 13f-tracker clone(data/*.csv, 조회 전 git pull로 최신화)
- 보안: TELEGRAM_CHAT_ID 지정 대화만 응답
- 운영: systemd databot.service (죽으면 자동 재시작)
"""
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
TRADE_DIR = Path(os.environ.get("TRADE_PULSE_DIR",
                                str(Path.home() / "trade-pulse")))
VENV_PY = str(Path.home() / "venv" / "bin" / "python")


def load_env():
    p = Path.home() / "bots" / "databot.env"
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())


HELP = (
    "🧭 한곳에서 묻기\n"
    "/오늘 — 어제 저녁 이후 온 글을 방별로 한눈에\n"
    "/보유 — 내 종목 하루 한 장(종가·수급·공매도·공시·뉴스·일정)\n"
    "/종목 삼성전자 — 한 종목 조회 + 최근 7일 알림에 나온 글\n"
    "/일정 — 내 종목의 풀리는 물량 + 반도체 주간 캘린더\n"
    "/회사 리벨리온 — 비상장사의 투자·기관 보유·상장 준비, 상장사면 전환사채 조건·상환 압박\n"
    "\n"
    "📊 증시데이터 조회 명령\n"
    "/13f 버크셔 — 펀드명 일부로 최근 분기 13F 요약\n"
    "/펀드목록 — 조회 가능한 펀드\n"
    "/수출 — 최신 수출입 잠정치 (약 15초 소요)\n"
    "/신호 005930 — 종목의 봇 신호 이력·채점 결과 (이름 일부도 가능)\n"
    "\n정기 발송(13F 시즌·수출입·마감스캔·시그널보드)은 평소처럼 자동으로 옵니다."
)


def funds():
    return json.loads((BASE_DIR / "funds.json").read_text(encoding="utf-8"))


def latest_csv(cik):
    files = sorted((BASE_DIR / "data").glob(f"{cik}_*.csv"))
    return files[-1] if files else None


def summarize_fund(fund):
    path = latest_csv(fund["cik"])
    if not path:
        return f"{fund['name']}: 저장된 분기 데이터가 없습니다."
    period = path.stem.split("_", 1)[1]
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    for r in rows:
        for k in ("w_cur", "w_prev", "w_pp", "value"):
            r[k] = float(r[k] or 0)
    total = sum(r["value"] for r in rows)
    unit = total / 1e9

    def fmt(r, note):
        pc = f"[{r['putcall']}]" if r["putcall"] else ""
        return f"· {r['issuer'][:22]}{pc} {note}"

    lines = [f"🐋 {fund['name']} ({fund['tag']})",
             f"기준 {period} · 운용규모 ${unit:,.1f}B · "
             f"{sum(1 for r in rows if r['kind'] != 'EXIT')}종목"]
    tops = sorted([r for r in rows if r["kind"] != "EXIT"],
                  key=lambda r: -r["w_cur"])[:5]
    lines += ["", "🏆 상위 보유"] + [fmt(r, f"{r['w_cur']:.1f}%") for r in tops]
    news = sorted([r for r in rows if r["kind"] == "NEW"],
                  key=lambda r: -r["w_cur"])[:3]
    if news:
        lines += ["", "🆕 신규"] + [fmt(r, f"{r['w_cur']:.1f}%") for r in news]
    exits = sorted([r for r in rows if r["kind"] == "EXIT"],
                   key=lambda r: -r["w_prev"])[:3]
    if exits:
        lines += ["", "🗑 청산"] + [fmt(r, f"(전분기 {r['w_prev']:.1f}%)")
                                    for r in exits]
    moves = sorted([r for r in rows if r["kind"] in ("ADD", "TRIM")],
                   key=lambda r: -abs(r["w_pp"]))[:3]
    if moves:
        lines += ["", "↕️ 주요 증감"] + [
            fmt(r, f"{r['w_pp']:+.1f}pp → {r['w_cur']:.1f}%") for r in moves]
    return "\n".join(lines)


CODEX_DIR = Path(os.environ.get("CODEX_DIR", str(Path.home() / "codex")))


def assistant(sub, args):
    """통합 비서 명령(/오늘 /보유 /종목 /일정)의 답글 — (글, 'HTML'). 만들기는 CODEX 쪽 스크립트가 한다."""
    try:
        r = subprocess.run([VENV_PY, "assistant_reply.py", sub, *args], cwd=str(CODEX_DIR),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150)
        out = (r.stdout or "").strip()
        return (out, "HTML") if out else "답을 만들지 못했습니다. 잠시 뒤 다시 보내 주세요."
    except subprocess.TimeoutExpired:
        return "자료를 받는 데 시간이 너무 걸립니다. 잠시 뒤 다시 보내 주세요."
    except Exception as e:
        return f"조회 오류: {type(e).__name__}"


def company(args):
    """비상장 회사 조회의 답글 — (글, 'HTML')."""
    try:
        r = subprocess.run([VENV_PY, "-X", "utf8", "deal_board.py", "--card=" + " ".join(args)[:60]], cwd=str(Path.home() / "secondary" / "scripts"),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        out = (r.stdout or "").strip()
        return (out, "HTML") if out else "답을 만들지 못했습니다. 잠시 뒤 다시 보내 주세요."
    except subprocess.TimeoutExpired:
        return "자료를 읽는 데 시간이 너무 걸립니다. 잠시 뒤 다시 보내 주세요."
    except Exception as e:
        return f"조회 오류: {type(e).__name__}"


def handle(text):
    parts = text.strip().split()
    if not parts:
        return None
    cmd = parts[0].lstrip("/").lower()
    cmd = cmd.split("@")[0]          # '/today@marketdata_0796_bot' 꼴
    # 텔레그램 메뉴 버튼용 영문 별칭 (메뉴 등록은 영문만 허용)
    cmd = {"f13": "13f", "funds": "펀드목록", "trade": "수출",
           "signal": "신호", "signals": "신호",
           "today": "오늘", "my": "보유", "stock": "종목", "cal": "일정", "company": "회사"}.get(cmd, cmd)

    if cmd in ("start", "도움말", "help"):
        return HELP

    # 11/16 통합 비서 명령 — 답은 CODEX의 assistant_reply.py 가 만든다(HTML)
    if cmd in ("오늘", "보유", "종목", "일정"):
        sub = {"오늘": "today", "보유": "my", "종목": "stock", "일정": "cal"}[cmd]
        if sub == "stock" and len(parts) < 2:
            return "형식: /종목 삼성전자 (이름 일부나 종목코드 6자리)"
        return assistant(sub, parts[1:] if sub == "stock" else [])

    # 2027-01-02 비상장 회사 한 장 — 답은 ~/secondary/scripts/deal_board.py 가 만든다(HTML)
    if cmd == "회사":
        if len(parts) < 2:
            return "형식: /회사 리벨리온 (이름 일부도 됩니다)"
        return company(parts[1:])

    if cmd == "펀드목록":
        return "조회 가능한 펀드:\n" + "\n".join(
            f"· {f['name']} ({f['tag']})" for f in funds())

    if cmd == "13f":
        if len(parts) < 2:
            return "형식: /13f 펀드명일부 (예: /13f 버크셔)"
        # 최신 데이터로 갱신 (깃헙 Actions가 커밋한 분기 CSV)
        subprocess.run(["git", "-C", str(BASE_DIR), "pull", "-q"],
                       capture_output=True, timeout=60)
        key = " ".join(parts[1:]).casefold()
        alias = {"버크셔": "berkshire", "버핏": "berkshire", "아인혼": "dme",
                 "그린라이트": "dme", "드러켄밀러": "duquesne", "애크먼": "pershing",
                 "테퍼": "appaloosa", "클라만": "baupost", "엘리엇": "elliott",
                 "서드포인트": "third"}
        key = alias.get(key, key)
        hits = [f for f in funds() if key in f["name"].casefold()]
        if not hits:
            return f"'{' '.join(parts[1:])}' 와 맞는 펀드가 없습니다. /펀드목록 참고"
        return summarize_fund(hits[0])

    if cmd == "신호":
        # 알림 성과 신호 이력 조회 — signals.jsonl(전 봇 공용) + 주간 채점 결과
        if len(parts) < 2:
            return "형식: /신호 종목코드6자리 또는 /신호 종목명일부"
        query = " ".join(parts[1:]).strip()
        sig_path = Path.home() / "bots" / "signals.jsonl"
        entries = []
        if sig_path.exists():
            for line in sig_path.read_text(encoding="utf-8-sig").splitlines():
                try:
                    s = json.loads(line)
                except ValueError:
                    continue
                if s.get("code") == query or (
                        not query.isdigit() and query in (s.get("name") or "")):
                    entries.append(s)
        if not entries:
            return (f"'{query}' 관련 기록된 신호가 없습니다.\n"
                    "(신호 기록은 방산·스파이크 등 종목 특정 알림 발송 시 쌓입니다)")
        scored = {}
        try:
            scored = json.loads((Path.home() / "bots" / "signals_scored.json")
                                .read_text(encoding="utf-8-sig"))
        except Exception:
            pass
        name = entries[-1].get("name") or query
        lines = [f"🎯 {name} 신호 이력 (총 {len(entries)}건, 최근 8건)"]
        for s in sorted(entries, key=lambda x: x.get("ts", ""), reverse=True)[:8]:
            key = f"{s['ts']}|{s['code']}|{s.get('bot', '')}"
            sc = scored.get(key, {})
            perf = " ".join(f"T+{h} {sc[f'r{h}']:+.1f}%"
                            for h in (1, 5, 20) if f"r{h}" in sc) or "채점 대기"
            arrow = {"up": "▲", "down": "▼"}.get(s.get("dir", ""), "")
            lines.append(f"· {s['ts'][5:16]} [{s['bot']}] {arrow}{s.get('note', '')} — {perf}")
        return "\n".join(lines)

    if cmd in ("수출", "수출입"):
        try:
            r = subprocess.run([VENV_PY, "pulse.py", "--dry"],
                               cwd=str(TRADE_DIR), capture_output=True,
                               text=True, timeout=120)
            out = (r.stdout or "").strip()
            return out if out else f"조회 실패: {(r.stderr or '')[-200:]}"
        except Exception as e:
            return f"조회 오류: {e}"

    return None


SCRAP_LEDGER = Path(os.environ.get("SCRAP_LEDGER", str(Path.home() / "bots" / "scrap_ledger.jsonl")))
REACTION_LEDGER = Path(os.environ.get("REACTION_LEDGER", str(Path.home() / "bots" / "reactions.jsonl")))


def _append(path, row):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:      # 기록 실패가 대화봇을 멈추면 안 된다
        print(f"[warn] 기록 실패 {path.name}: {type(e).__name__}")


def scrap_row(post, edited=False):
    """스크랩방 글 하나 → 장부 한 줄(본문 앞부분·출처 채널·링크). 주간 요약(CODEX scrap_weekly.py)의 재료."""
    text = post.get("text") or post.get("caption") or ""
    ents = post.get("entities") or post.get("caption_entities") or []
    urls = [e["url"] for e in ents if e.get("type") == "text_link" and e.get("url")]
    for e in ents:
        if e.get("type") == "url":
            urls.append(text.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le", "ignore"))
    origin = post.get("forward_origin") or {}
    chat = origin.get("chat") or post.get("forward_from_chat") or {}
    source = chat.get("title") or origin.get("sender_user_name") or (origin.get("sender_user") or {}).get("first_name") or ""
    media = next((k for k in ("photo", "video", "document", "animation", "audio", "voice") if post.get(k)), "")
    return {"id": post.get("message_id"), "date": post.get("date"), "edited": bool(edited), "text": text[:3000],
            "source": source, "source_user": chat.get("username") or "", "urls": urls[:8], "media": media,
            "group": post.get("media_group_id") or ""}


def record_scrap(post, edited=False):
    if str((post.get("chat") or {}).get("id")) != os.environ.get("SCRAP_CHAT_ID", "-1001194670353"):
        return
    _append(SCRAP_LEDGER, scrap_row(post, edited))


def record_reaction(rc):
    """채널 글의 반응 수(익명 집계) → 장부. 같은 글의 최신 줄이 지금 값이다."""
    counts = {}
    for item in rc.get("reactions") or []:
        kind = item.get("type") or {}
        key = kind.get("emoji") or kind.get("custom_emoji_id") or kind.get("type") or "?"
        counts[key] = item.get("total_count", 0)
    _append(REACTION_LEDGER, {"chat": (rc.get("chat") or {}).get("id"), "message_id": rc.get("message_id"),
                              "date": rc.get("date"), "reactions": counts})


def send_reply(api, chat_id, reply):
    """답글 발송. reply 가 (글, 'HTML') 꼴이면 꾸밈 글로 보내고, 텔레그램이 꾸밈을 거절하면 태그를 벗겨 다시 보낸다."""
    import html as _html
    import re as _re
    text, mode = reply if isinstance(reply, tuple) else (reply, None)
    payload = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True}
    if mode:
        payload["parse_mode"] = mode
    r = requests.post(f"{api}/sendMessage", json=payload, timeout=20)
    if mode and r.status_code == 400:
        payload.pop("parse_mode")
        payload["text"] = _html.unescape(_re.sub(r"<[^>]+>", "", text))[:4000]
        requests.post(f"{api}/sendMessage", json=payload, timeout=20)


def main():
    load_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    allowed = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not allowed:
        sys.exit("~/bots/databot.env 에 TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID 필요")
    api = f"https://api.telegram.org/bot{token}"
    offset = 0
    print("query_bot 시작")
    # 11/16: 대화 명령 말고도 ① 스크랩방에 올라온 글(주간 요약용) ② 채널 글의 반응 수(👍·👎 집계용)를 받는다
    wanted = json.dumps(["message", "channel_post", "edited_channel_post", "message_reaction_count"])
    while True:
        try:
            r = requests.get(f"{api}/getUpdates",
                             params={"offset": offset, "timeout": 50, "allowed_updates": wanted},
                             timeout=60).json()
            for u in r.get("result", []):
                offset = u["update_id"] + 1
                post = u.get("channel_post") or u.get("edited_channel_post")
                if post:
                    record_scrap(post, edited="edited_channel_post" in u)
                    continue
                if u.get("message_reaction_count"):
                    record_reaction(u["message_reaction_count"])
                    continue
                msg = u.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = msg.get("text", "")
                if chat_id != str(allowed) or not text:
                    continue
                reply = handle(text)
                if reply:
                    send_reply(api, chat_id, reply)
        except Exception as e:
            print(f"[warn] {e}")
            time.sleep(10)


if __name__ == "__main__":
    main()
