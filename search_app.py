"""법령 검색 웹 애플리케이션 (Flask + SQLite FTS5)

사용법:
    python search_app.py
    python search_app.py --db laws.db --port 8080
"""

import argparse
import sqlite3
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

WEB_DIR = Path(__file__).parent / "web"


def create_app(db_path: Path) -> Flask:
    app = Flask(__name__, static_folder=str(WEB_DIR))

    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row

    # -------------------------------------------------------------------
    # 정적 파일
    # -------------------------------------------------------------------
    @app.route("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    # -------------------------------------------------------------------
    # API
    # -------------------------------------------------------------------
    @app.route("/api/stats")
    def api_stats():
        rows = conn.execute(
            "SELECT lt.category, COUNT(*) as cnt "
            "FROM laws l JOIN law_types lt ON lt.id = l.type_id "
            "GROUP BY lt.category ORDER BY cnt DESC"
        ).fetchall()
        fields = conn.execute(
            "SELECT c.code, c.name, COUNT(*) as cnt "
            "FROM laws l JOIN law_categories c ON c.code = l.category_code "
            "GROUP BY c.code ORDER BY c.code"
        ).fetchall()
        total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        total_laws = conn.execute("SELECT COUNT(*) FROM laws").fetchone()[0]
        return jsonify({
            "categories": [{"name": r["category"], "count": r["cnt"]} for r in rows],
            "fields": [{"code": r["code"], "name": r["name"], "count": r["cnt"]} for r in fields],
            "total_laws": total_laws,
            "total_articles": total_articles,
        })

    @app.route("/api/search")
    def api_search():
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "")
        field = request.args.get("field", "")
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 50))

        if not query:
            return jsonify({"results": [], "total": 0, "page": page})

        safe_query = query
        for ch in '"*(){}[]':
            safe_query = safe_query.replace(ch, "")
        if not safe_query.strip():
            return jsonify({"results": [], "total": 0, "page": page})

        count_sql = """
            SELECT COUNT(*)
            FROM articles_fts
            JOIN articles a ON a.id = articles_fts.rowid
            JOIN laws l ON l.id = a.law_id
            JOIN law_types lt ON lt.id = l.type_id
            WHERE articles_fts MATCH ?
        """
        params = [safe_query]
        if category:
            count_sql += " AND lt.category = ?"
            params.append(category)
        if field:
            count_sql += " AND l.category_code = ?"
            params.append(field)

        total = conn.execute(count_sql, params).fetchone()[0]

        search_sql = """
            SELECT l.id as law_id, l.title, l.department, lt.category,
                   g.id as group_id, g.folder_name,
                   a.article_no, a.article_title, a.chapter,
                   snippet(articles_fts, 2, '<mark>', '</mark>', '...', 40) as snippet
            FROM articles_fts
            JOIN articles a ON a.id = articles_fts.rowid
            JOIN laws l ON l.id = a.law_id
            JOIN law_types lt ON lt.id = l.type_id
            JOIN law_groups g ON g.id = l.group_id
            WHERE articles_fts MATCH ?
        """
        search_params = [safe_query]
        if category:
            search_sql += " AND lt.category = ?"
            search_params.append(category)
        if field:
            search_sql += " AND l.category_code = ?"
            search_params.append(field)

        search_sql += " ORDER BY rank LIMIT ? OFFSET ?"
        search_params.extend([per_page, (page - 1) * per_page])

        rows = conn.execute(search_sql, search_params).fetchall()

        results = []
        for r in rows:
            results.append({
                "law_id": r["law_id"],
                "title": r["title"],
                "department": r["department"],
                "category": r["category"],
                "group_id": r["group_id"],
                "folder_name": r["folder_name"],
                "article_no": r["article_no"],
                "article_title": r["article_title"],
                "chapter": r["chapter"],
                "snippet": r["snippet"],
            })

        return jsonify({"results": results, "total": total, "page": page, "per_page": per_page})

    @app.route("/api/law/<int:law_id>")
    def api_law_detail(law_id):
        law = conn.execute(
            """SELECT l.*, lt.name as type_name, lt.category, g.folder_name
               FROM laws l
               JOIN law_types lt ON lt.id = l.type_id
               JOIN law_groups g ON g.id = l.group_id
               WHERE l.id = ?""",
            (law_id,),
        ).fetchone()
        if not law:
            return jsonify({"error": "not found"}), 404

        articles = conn.execute(
            "SELECT * FROM articles WHERE law_id = ? ORDER BY id", (law_id,)
        ).fetchall()

        return jsonify({
            "law": dict(law),
            "articles": [dict(a) for a in articles],
        })

    @app.route("/api/law/<int:law_id>/history")
    def api_law_history(law_id):
        rows = conn.execute(
            """SELECT commit_hash, commit_date, amendment_type, message
               FROM law_history
               WHERE law_id = ?
               ORDER BY commit_date DESC""",
            (law_id,),
        ).fetchall()
        return jsonify({"history": [dict(r) for r in rows]})

    @app.route("/api/group/<int:group_id>")
    def api_group_laws(group_id):
        rows = conn.execute(
            """SELECT l.id, l.title, lt.name as type_name, lt.category, l.hierarchy,
                      l.status, l.department
               FROM laws l
               JOIN law_types lt ON lt.id = l.type_id
               WHERE l.group_id = ?
               ORDER BY l.hierarchy, l.title""",
            (group_id,),
        ).fetchall()
        return jsonify({"laws": [dict(r) for r in rows]})

    return app


def main():
    parser = argparse.ArgumentParser(description="법령 검색 웹 서버")
    parser.add_argument(
        "--db", type=Path, default=Path(__file__).parent / "laws.db",
        help="DB 파일 경로 (기본값: ./laws.db)",
    )
    parser.add_argument("--port", type=int, default=8080, help="서버 포트 (기본값: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 열기 비활성화")
    args = parser.parse_args()

    db_path = args.db.resolve()
    if not db_path.exists():
        print(f"오류: DB 파일을 찾을 수 없습니다: {db_path}")
        print(f"먼저 build_db.py를 실행하세요.")
        raise SystemExit(1)

    app = create_app(db_path)
    print(f"DB: {db_path}")
    print(f"http://localhost:{args.port}")
    if not args.no_browser:
        webbrowser.open(f"http://localhost:{args.port}")
    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
