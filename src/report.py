"""集めた投稿を数え、Claude に読ませてレポートを作り、GitHub の Issue に投稿する。

使い方:
  python src/report.py              # 最新日のレポートを作って Issue に投稿
  python src/report.py --no-post    # 投稿せず report.md に書き出すだけ（試運転用）
"""
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")


def score(p: dict) -> int:
    m = p.get("public_metrics", {})
    return m.get("like_count", 0) + 2 * m.get("retweet_count", 0) + 2 * m.get("quote_count", 0) + m.get("reply_count", 0)


def trend_groups(day: dict) -> list[dict]:
    return [g for g in day["groups"] if g.get("kind", "trend") == "trend"]


def idea_groups(day: dict) -> list[dict]:
    return [g for g in day["groups"] if g.get("kind") == "idea"]


def word_counts(day: dict) -> dict:
    counts = {}
    for g in trend_groups(day):
        for w in g["words"]:
            parts = w.split()
            counts[w] = sum(1 for p in g["posts"] if all(x in p.get("text", "") for x in parts))
    return counts


def load_days() -> list[dict]:
    files = sorted(DATA.glob("????-??-??.json"))
    if not files:
        sys.exit("data/ に集計データがありません。先に collect.py を実行してください")
    return [json.loads(f.read_text(encoding="utf-8")) for f in files[-8:]]


def unique_posts(day: dict, groups: list[dict] | None = None) -> list[dict]:
    """複数グループに同じ投稿が入ることがあるので、投稿IDで重複を除いて反応順に並べる。"""
    seen = {}
    for g in (trend_groups(day) if groups is None else groups):
        for p in g["posts"]:
            seen.setdefault(p["id"], {**p, "group": g["name"]})
    return sorted(seen.values(), key=score, reverse=True)


def build_numbers(days: list[dict]) -> tuple[str, list[dict]]:
    today, past = days[-1], days[:-1]
    now = word_counts(today)
    lines = ["| キーワード | 件数 | 過去平均 | 変化 |", "|---|---:|---:|---|"]
    for w, n in sorted(now.items(), key=lambda x: -x[1]):
        if past:
            avg = sum(word_counts(d).get(w, 0) for d in past) / len(past)
            if not avg:
                mark = "🆕新しく出現" if n >= 5 else ""
            elif n >= avg * 1.5 and n >= 5:
                mark = "🔺急増"
            elif n <= avg * 0.5:
                mark = "🔻減少"
            else:
                mark = ""
            lines.append(f"| {w} | {n} | {avg:.1f} | {mark} |")
        else:
            lines.append(f"| {w} | {n} | - | 初日 |")

    return "\n".join(lines), unique_posts(today)[:30]


def ask_claude(date: str, table: str, top: list[dict], all_posts: list[dict], ideas: str = "") -> str:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return "_（ANTHROPIC_API_KEY が未設定のため、AIの分析は省略しました）_"

    sample = "\n".join(
        f"- [{p['group']}] ♥{p.get('public_metrics', {}).get('like_count', 0)} {p.get('text', '').replace(chr(10), ' ')[:200]}"
        for p in all_posts[:250]
    )
    prompt = f"""あなたは一棟収益物件の仕入れ・買取再販・仲介を行う不動産会社の参謀です。
以下は {date} にX（旧Twitter）で投稿された不動産関連の投稿です。

## キーワードの件数（過去7日平均との比較）
{table}

## 投稿（反応の大きい順）
{sample}

次の見出しで、日本語で簡潔にまとめてください。推測は推測と明記し、投稿にない事実は書かないこと。
### 今日の要点（3行）
### 目立った話題（最大5つ。話題ごとに何が言われているかを1〜2文）
### 投資家・大家が気にしていること
### 融資・金利まわりの空気感
### 自社への示唆（仕入れ・出口・発信ネタに使えそうな点を最大3つ）
### 自社に取り入れられそうな仕組み（下の「ネタ」投稿から、社内システム・教材・見える化として真似できそうなものを最大3つ。何を作れば良いかを1文で）

## ネタ（業務の仕組み・見える化・AI活用の投稿）
{ideas}
"""
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]},
        timeout=120,
    )
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"])


def build_report(days: list[dict]) -> tuple[str, str]:
    today = days[-1]
    table, top = build_numbers(days)
    all_posts = unique_posts(today)
    idea_text = "\n".join(
        f"- ♥{p.get('public_metrics', {}).get('like_count', 0)} {p.get('text', '').replace(chr(10), ' ')[:200]}"
        for p in unique_posts(today, idea_groups(today))[:40]
    )
    analysis = ask_claude(today["date"], table, top, all_posts, idea_text)

    links = "\n".join(
        f"- [{p['group']}] ♥{p.get('public_metrics', {}).get('like_count', 0)} "
        f"🔁{p.get('public_metrics', {}).get('retweet_count', 0)} "
        f"[@{p.get('username') or '?'}](https://x.com/{p.get('username') or 'i'}/status/{p['id']}) "
        f"{p.get('text', '').replace(chr(10), ' ')[:80]}"
        for p in top[:10]
    )
    ideas = unique_posts(today, idea_groups(today))
    idea_links = "\n".join(
        f"- [{p['group']}] ♥{p.get('public_metrics', {}).get('like_count', 0)} "
        f"[@{p.get('username') or '?'}](https://x.com/{p.get('username') or 'i'}/status/{p['id']}) "
        f"{p.get('text', '').replace(chr(10), ' ')[:100]}"
        for p in ideas[:10]
    ) or "（該当なし）"
    total = len(all_posts)
    title = f"不動産トレンド {today['date']}"
    body = f"""{analysis}

---
## キーワード件数（取得 {total} 件）
{table}

## 反応の大きい投稿 TOP10
{links}

## 💡 ダブルに取り入れられそうなネタ TOP10
{idea_links}
"""
    return title, body


def post_issue(title: str, body: str) -> None:
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and token):
        sys.exit("GITHUB_REPOSITORY / GITHUB_TOKEN が未設定です（--no-post で試運転できます）")
    r = requests.post(
        f"https://api.github.com/repos/{repo}/issues",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json={"title": title, "body": body},
        timeout=30,
    )
    r.raise_for_status()
    print("Issue:", r.json()["html_url"])


def main() -> None:
    title, body = build_report(load_days())
    if "--no-post" in sys.argv:
        (ROOT / "report.md").write_text(f"# {title}\n\n{body}", encoding="utf-8")
        print("report.md に書き出しました")
    else:
        post_issue(title, body)


if __name__ == "__main__":
    main()
