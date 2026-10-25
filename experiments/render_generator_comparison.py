"""Render private benchmark outputs without copying profiles or API credentials."""

import argparse
import html
import json
import statistics
from pathlib import Path


def escape(value):
    return html.escape(str(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory
    results = []
    for phase in ("generation", "followup"):
        path = directory / f"{phase}-results.json"
        if path.exists():
            results.extend(json.loads(path.read_text(encoding="utf-8")))
    ratings_path = directory / "ratings.json"
    ratings = json.loads(ratings_path.read_text(encoding="utf-8")) if ratings_path.exists() else {}
    supplementary_path = directory / "generation-attempt2-results.json"
    supplementary = (
        json.loads(supplementary_path.read_text(encoding="utf-8"))
        if supplementary_path.exists()
        else []
    )
    chunks = [
        '<!doctype html><html lang="ru"><meta charset="utf-8">',
        "<title>Сравнение генераторов — Альфа-Хак</title>",
        "<style>body{font:16px/1.6 system-ui;max-width:1200px;margin:40px auto;padding:0 24px;"
        "background:#f5f6fa;color:#182234}table{border-collapse:collapse;width:100%}"
        "td,th{padding:10px;border:1px solid #ccd2df;text-align:left}"
        "article,details{background:white;padding:20px;margin:18px 0;border-radius:12px}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere}blockquote{border-left:4px solid #b22;"
        "padding-left:16px}small{color:#526078}a{color:#9b1035}</style>",
        "<h1>Сравнение шести генераторов</h1>",
        "<p>25 октября 2026. Пять профилей, общий CPU-отбор Mixedbread, полные тексты. "
        "Один вызов на ячейку, без ограничения выходных токенов. Два одновременных запроса. "
        "Оценки содержания субъективные; валидность проверяет код проекта. "
        "Скорость включает шлюз и сеть, это не чистая скорость модели. "
        "Первый таймаут Qwen VL сохранён; отдельно показан повтор с ожиданием до 600 секунд. "
        "В чате использован один последовательный поток вызовов, вопрос кнопки «Что проверить?»; "
        "общая параллельность вместе с повтором — не более двух запросов.</p>",
        "<table><tr><th>Модель</th><th>Дайджест /10</th><th>Разборы валидны</th>"
        "<th>Медиана, с</th><th>Диапазон, с</th><th>Чат /10</th><th>Чат валиден</th></tr>",
    ]
    for model in sorted({row["model"] for row in results}):
        generated = [r for r in results if r["model"] == model and r["phase"] == "generation"]
        chats = [r for r in results if r["model"] == model and r["phase"] == "followup"]
        durations = [r["seconds"] for r in generated]
        rating = ratings.get(model, {})
        score = rating.get("score", "—")
        chunks.append(
            f"<tr><td><a href='#{escape(model)}'>{escape(model)}</a></td><td>{score}</td>"
            f"<td>{sum(r['success'] for r in generated)}/{len(generated)}</td>"
            f"<td>{statistics.median(durations):.1f}</td>"
            f"<td>{min(durations):.1f}–{max(durations):.1f}</td>"
            f"<td>{rating.get('chat_score', '—')}</td>"
            f"<td>{sum(r['success'] for r in chats)}/{len(chats)}</td></tr>"
        )
    chunks.append("</table>")
    for model in sorted({row["model"] for row in results}):
        chunks.append(f"<h2 id='{escape(model)}'>{escape(model)}</h2>")
        rating = ratings.get(model, {})
        if rating:
            chunks.append(f"<article>{escape(rating.get('notes', ''))}</article>")
        for result in (r for r in [*results, *supplementary] if r["model"] == model):
            body = json.loads(result["request"]["messages"][1]["content"])
            titles = {row["id"]: row["title"] for row in body["NEWS"]}
            value = result.get("raw_output")
            state = "валидно" if result["success"] else "ошибка"
            label = f"{result['company']} / {result['role']} / {result['phase']}"
            if result.get("attempt", 1) != 1:
                label += f" / попытка {result['attempt']}"
            chunks.append(
                f"<details open><summary><b>{escape(label)}</b> — {state}, "
                f"{result['seconds']:.1f} с</summary>"
            )
            case_key = f"{result['company']}/{result['role']}"
            section = "cases" if result["phase"] == "generation" else "chat_cases"
            assessment = rating.get(section, {}).get(case_key)
            if assessment:
                displayed_score = assessment["score"] if assessment["score"] is not None else "—"
                chunks.append(
                    f"<p><b>Оценка: {displayed_score}/10.</b> {escape(assessment['notes'])}</p>"
                )
            if result.get("error"):
                chunks.append(f"<p><b>{escape(result['error']['message'])}</b></p>")
            if isinstance(value, dict) and "cards" in value:
                if not value["cards"]:
                    chunks.append("<p>Модель вернула пустой дайджест.</p>")
                for card in value["cards"]:
                    chunks.append(f"<article><h3>{escape(titles.get(card['news_id']))}</h3>")
                    chunks.append(f"<blockquote>{escape(card['source_quote'])}</blockquote>")
                    chunks.append(f"<p>{escape(card['why_relevant'])}</p>")
                    for key, heading in (
                        ("risks", "Риски"),
                        ("opportunities", "Возможности"),
                        ("checks", "Что проверить"),
                    ):
                        chunks.append(f"<b>{heading}</b><ul>")
                        chunks.extend(f"<li>{escape(item)}</li>" for item in card.get(key, []))
                        chunks.append("</ul>")
                    chunks.append("</article>")
            elif isinstance(value, dict) and "answer" in value:
                chunks.append(f"<pre>{escape(value['answer'])}</pre>")
            elif isinstance(value, str) and result["phase"] == "followup":
                chunks.append(f"<pre>{escape(value)}</pre>")
            chunks.append(
                f"<small>Вход без ID модели: {escape(result['input_hash_without_model'])}</small>"
            )
            chunks.append("<details><summary>Исходные новости: полные тексты</summary>")
            for source in body["NEWS"]:
                chunks.append(f"<h4>{escape(source['title'])}</h4>")
                chunks.append(f"<pre>{escape(source['text'])}</pre>")
            chunks.append("</details>")
            chunks.append("</details>")
    chunks.append("</html>")
    destination = directory / "comparison.html"
    destination.write_text("\n".join(chunks), encoding="utf-8")
    print(destination.resolve())


if __name__ == "__main__":
    main()
