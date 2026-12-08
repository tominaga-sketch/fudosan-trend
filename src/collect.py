"""X API から前日分の不動産関連投稿を集めて data/YYYY-MM-DD.json に保存する。"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
JST = timezone(timedelta(hours=9))
SEARCH_URL = "https://api.x.com/2/tweets/search/recent"
COUNTS_URL = "https://api.x.com/2/tweets/counts/recent"


def term(w: str) -> str:
    # 空白を含む語は「両方含む」扱いにするため括弧でくくる
    return f"({w})" if " " in w else w


def build_query(group: dict, common_filter: str, words: list[str] | None = None) -> str:
    q = "(" + " OR ".join(term(w) for w in (words or group["words"])) + ")"
    if group.get("must_include_one"):
        q += " (" + " OR ".join(group["must_include_one"]) + ")"
    return f"{q} {group.get('extra_filter', '')} {common_filter}".strip()


def count_posts(query: str, token: str, start: datetime, end: datetime) -> int | None:
    """X全体での投稿数（本文は読まない）。取れなければ None。"""
    params = {
        "query": query,
        "start_time": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "end_time": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "granularity": "day",
    }
    for _ in range(3):
        r = requests.get(COUNTS_URL, headers={"Authorization": f"Bearer {token}"}, params=params, timeout=30)
        if r.status_code == 429:
            wait = int(r.headers.get("x-rate-limit-reset", time.time() + 60)) - int(time.time())
            time.sleep(max(wait, 5))
            continue
        if not r.ok:
            print(f"  件数カウント失敗 {r.status_code}: {r.text[:200]}", file=sys.stderr)
            return None
        return r.json().get("meta", {}).get("total_tweet_count", 0)
    return None


def search(query: str, token: str, start: datetime, end: datetime, limit: int) -> tuple[list, dict]:
    headers = {"Authorization": f"Bearer {token}"}
    params = {
        "query": query,
        "start_time": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "end_time": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "max_results": min(100, max(10, limit)),
        "tweet.fields": "created_at,public_metrics,author_id,lang",
        "expansions": "author_id",
        "user.fields": "username,name,public_metrics",
        "sort_order": "relevancy",
    }
    posts, users = [], {}
    while len(posts) < limit:
        r = requests.get(SEARCH_URL, headers=headers, params=params, timeout=30)
        if r.status_code == 429:
            wait = int(r.headers.get("x-rate-limit-reset", time.time() + 60)) - int(time.time())
            print(f"  レート制限。{max(wait, 5)}秒待ちます", file=sys.stderr)
            time.sleep(max(wait, 5))
            continue
        r.raise_for_status()
        body = r.json()
        posts += body.get("data", [])
        for u in body.get("includes", {}).get("users", []):
            users[u["id"]] = u
        nxt = body.get("meta", {}).get("next_token")
        if not nxt:
            break
        params["next_token"] = nxt
    return posts[:limit], users


def main() -> None:
    token = os.environ.get("X_BEARER_TOKEN")
    if not token:
        sys.exit("X_BEARER_TOKEN が設定されていません")

    cfg = yaml.safe_load((ROOT / "config" / "keywords.yml").read_text(encoding="utf-8"))
    # 対象は「前日0時〜24時（日本時間）」。X API の end_time は現在より10秒以上前である必要がある
    today = datetime.now(JST).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = today - timedelta(days=1), today
    day = start.strftime("%Y-%m-%d")

    out = {"date": day, "groups": []}
    groups = [dict(g, kind="trend") for g in cfg["groups"]] + [dict(g, kind="idea") for g in cfg.get("idea_groups", [])]
    counts_ok = True  # 件数APIが使えない契約なら、以後は試さない
    for g in groups:
        query = build_query(g, cfg.get("common_filter", ""))
        print(f"[{g['name']}] {query}")
        posts, users = search(query, token, start, end, g.get("max_posts", 100))
        for p in posts:
            u = users.get(p.get("author_id"), {})
            p["username"] = u.get("username")
            p["followers"] = u.get("public_metrics", {}).get("followers_count")
        entry = {"name": g["name"], "kind": g["kind"], "words": g["words"], "query": query, "posts": posts}
        if g["kind"] == "trend" and counts_ok:
            # キーワードごとに「X全体で何件あったか」を数える（上限100件の影響を受けない本当の件数）
            counts = {}
            for w in g["words"]:
                n = count_posts(build_query(g, cfg.get("common_filter", ""), [w]), token, start, end)
                if n is None:
                    counts_ok = False
                    break
                counts[w] = n
            if counts_ok:
                entry["counts"] = counts
                print(f"  件数: {counts}")
        out["groups"].append(entry)
        print(f"  {len(posts)}件")

    path = ROOT / "data" / f"{day}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"保存: {path}")


if __name__ == "__main__":
    main()
