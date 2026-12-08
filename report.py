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
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")


def score(p: dict) -> int:
    m = p.get("public_metrics", {})
    return m.get("like_count", 0) + 2 * m.get("retweet_count", 0) + 2 * m.get("quote_count", 0) + m.get("reply_count", 0)


def trend_groups(day: dict) -> list[dict]:
    return [g for g in day["groups"] if g.get("kind", "trend") == "trend"]


def idea_groups(day: dict) -> list[dict]:
    return [g for g in day["groups"] if g.get("kind") == "idea"]


def has_real_counts(day: dict) -> bool:
    return all("counts" in g for g in trend_groups(day))


def word_counts(day: dict) -> dict:
    """X全体の件数（counts）があればそれを、無ければ集めた投稿の中で数えた件数を返す。"""
    if has_real_counts(day):
        return {w: n for g in trend_groups(day) for w, n in g["counts"].items()}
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
    real = has_real_counts(today)
    past = [d for d in past if has_real_counts(d) == real]  # 数え方が違う日は比べない
    now = word_counts(today)
    note = "X全体の件数" if real else "⚠️取得した投稿の中で数えた件数（X全体ではない）"
    lines = [f"_{note}_", "", "| キーワード | 件数 | 過去平均 | 変化 |", "|---|---:|---:|---|"]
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


def url(p: dict) -> str:
    return f"https://x.com/{p.get('username') or 'i'}/status/{p['id']}"


def metrics(p: dict) -> str:
    m = p.get("public_metrics", {})
    return f"♥{m.get('like_count', 0)} 🔁{m.get('retweet_count', 0)} 💬{m.get('reply_count', 0)}"


def numbered(posts: list[dict], n: int, start: int = 1) -> str:
    return "\n".join(
        f"[{i}] ({p['group']}) {metrics(p)} フォロワー{p.get('followers') or '?'} {url(p)}\n    {p.get('text', '').replace(chr(10), ' ')[:220]}"
        for i, p in enumerate(posts[:n], start)
    )


PROMPT = """あなたは「電脳軍師」。株式会社ダブルチーム（一棟収益物件の仕入れ・買取再販・三為・仲介、リースバックも扱う不動産会社）の代表に、毎朝Xの不動産トレンドを報告する参謀です。
対象日: {date}

## キーワード件数（その日に取得した投稿の中での件数。過去7日平均との比較）
{table}

## 不動産関連の投稿（反応の大きい順。[番号] で引用できます）
{posts}

## 業務の仕組み・見える化・AI活用の投稿（取り入れネタ候補）
{ideas}

# 書き方のルール
- 日本語。忙しい社長がスマホで2分で読める密度。前置き・挨拶なし。
- 根拠になる投稿は必ず [番号](URL) の形でリンクする。投稿にない事実や数字は書かない。推測は「（推測）」と明記。
- 政治的な不満・愚痴だけの投稿は「世論の空気」として1行にまとめ、深追いしない。株・暗号資産など不動産と無関係な話は無視。
- 一般論は禁止。「一棟の仕入れ」「買取再販の出口」「融資打診」「リースバック」「X発信」のどれに効くかを具体的に書く。

# 出力（この見出しと順番で。Markdown）
## 🎯 今朝の結論
3行以内。今日いちばん大事な変化と、それがダブルにとって追い風か向かい風か。

## 📈 動いた話題
最大4つ。各話題: **見出し**（追い風/向かい風/中立）→ 何が起きているか1〜2文 → 根拠リンク。急増・新出のキーワードを優先。

## 🏢 一棟事業部への影響
表で。列: 領域（仕入れ／出口・売却／融資／リースバック／発信）｜影響（高・中・低）｜一言

## ✅ 今日やること
最大3つ。各項目に ①優先度（高・中・低） ②順番 ③最初の具体的な一歩（誰が・何を・どこで）。

## 💡 ダブルに取り入れたいネタ
取り入れネタ候補から最大2つ。各: 何を作るか（1文）／誰の何が楽になるか／作る手間（小・中・大）／元ネタリンク。良いネタがなければ「今日は該当なし」。

## 📣 発信ネタ（Xで反応を取れそうな切り口）
2つ。投稿の1行目の案だけ。
"""


def call_anthropic(prompt: str, key: str) -> str:
    # 新しい形式のキー（個人キー）は Authorization ヘッダー、古い形式は x-api-key で送る。両方試す。
    # キーの形だけ確認（中身は出さない）
    print(f"ANTHROPIC_API_KEY: 長さ={len(key)} sk-ant-で始まる={key.startswith('sk-ant-')} 空白を含む={any(c.isspace() for c in key)}")
    errors = []
    for headers in (
        {"Authorization": f"Bearer {key}", "anthropic-version": "2026-10-21"},
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    ):
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={**headers, "content-type": "application/json"},
            json={"model": MODEL, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]},
            timeout=300,
        )
        if r.ok:
            return "".join(b.get("text", "") for b in r.json()["content"])
        errors.append(f"{list(headers)[0]}: {r.status_code} {r.text[:200]}")
    raise RuntimeError(" / ".join(errors))


def call_github_models(prompt: str, token: str, model: str) -> str:
    """GitHub Actions に付いてくる GITHUB_TOKEN だけで使えるAI（追加のキー不要・無料枠）。"""
    r = requests.post(
        "https://models.github.ai/inference/chat/completions",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 3000, "temperature": 0.3},
        timeout=300,
    )
    try:
        return r.json()["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError(f"status={r.status_code} headers={dict(list(r.headers.items())[:8])} body={r.text[:300]!r}")


def build_prompt(date: str, table: str, posts: list[dict], ideas: list[dict], budget: int | None) -> str:
    """budget（文字数）を超えないよう、投稿の件数と長さを調整してプロンプトを作る。"""
    n_posts, n_ideas = (120, 40) if budget is None else (40, 12)
    while True:
        prompt = PROMPT.format(
            date=date,
            table=table,
            posts=numbered(posts, n_posts),
            ideas=numbered(ideas, n_ideas, start=201) or "（なし）",
        )
        if budget is None or len(prompt) <= budget or n_posts <= 10:
            return prompt
        n_posts -= 4
        n_ideas = max(4, n_ideas - 1)


def ask_claude(date: str, table: str, posts: list[dict], ideas: list[dict]) -> str:
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()  # 貼り付け時の空白・改行を除く
    gh = os.environ.get("GITHUB_TOKEN")
    attempts = []
    if key:
        attempts.append(("Claude", lambda: call_anthropic(build_prompt(date, table, posts, ideas, None), key)))
    if gh:
        # 無料枠は1回の入力が約8,000トークンまでなので、文字数を絞って渡す
        for model, budget in (("openai/gpt-4.1", 6500), ("openai/gpt-4.1", 4500), ("openai/gpt-4o-mini", 4500)):
            attempts.append((model, lambda m=model, b=budget: call_github_models(build_prompt(date, table, posts, ideas, b), gh, m)))
    for name, fn in attempts:
        try:
            text = fn()
            print("分析に使ったAI:", name)
            return text
        except Exception as e:  # 失敗したら次の手段へ
            detail = getattr(getattr(e, "response", None), "text", "")[:300]
            print(f"{name} で失敗: {e} {detail}", file=sys.stderr)
    return "> ⚠️ AIの分析に失敗しました。数字と投稿一覧のみお届けします。"


def trend_chart(days: list[dict]) -> str:
    """キーワード上位6つの推移を GitHub で表示できるグラフ（Mermaid）にする。"""
    real = has_real_counts(days[-1])
    days = [d for d in days if has_real_counts(d) == real]  # 数え方が違う日は混ぜない
    if len(days) < 2:
        return "_（推移グラフは2日分たまってから表示されます）_"
    latest = word_counts(days[-1])
    words = [w for w, _ in sorted(latest.items(), key=lambda x: -x[1])[:6]]
    labels = ", ".join(f'"{d["date"][5:]}"' for d in days)
    lines = ["```mermaid", "xychart-beta", '    title "主要キーワードの件数推移"', f"    x-axis [{labels}]", '    y-axis "件数"']
    legend = []
    for w in words:
        vals = ", ".join(str(word_counts(d).get(w, 0)) for d in days)
        lines.append(f"    line [{vals}]")
        legend.append(w)
    lines.append("```")
    return "\n".join(lines) + "\n線の順番: " + " / ".join(f"{i+1}.{w}" for i, w in enumerate(legend))


def build_report(days: list[dict]) -> tuple[str, str]:
    today = days[-1]
    table, top = build_numbers(days)
    all_posts = unique_posts(today)
    ideas = unique_posts(today, idea_groups(today))
    analysis = ask_claude(today["date"], table, all_posts, ideas)

    def link_list(posts: list[dict], n: int) -> str:
        return "\n".join(
            f"{i}. [@{p.get('username') or '?'}]({url(p)}) {metrics(p)}（{p['group']}）<br>{p.get('text', '').replace(chr(10), ' ')[:90]}"
            for i, p in enumerate(posts[:n], 1)
        ) or "（該当なし）"

    title = f"🏯 不動産トレンド {today['date']}"
    body = f"""{analysis}

---
<details><summary>📊 数字と推移（タップで開く）</summary>

{trend_chart(days)}

**キーワード件数**（取得 {len(all_posts)} 件）

{table}
</details>

<details><summary>🔥 反応の大きい投稿 TOP10</summary>

{link_list(top, 10)}
</details>

<details><summary>💡 取り入れネタ候補 TOP10</summary>

{link_list(ideas, 10)}
</details>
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
