"""대한민국 법령 Markdown 파일을 SQLite FTS5 데이터베이스로 구축합니다.

사용법:
    python build_db.py --data <legalize-kr 저장소의 kr 폴더 경로>
    python build_db.py --data D:/OpenSource/legalize-kr/kr
    python build_db.py --data D:/OpenSource/legalize-kr/kr --out laws.db
"""

import argparse
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import yaml

from law_categories import CATEGORIES, classify_law

# ---------------------------------------------------------------------------
# 법령구분 → 상위 카테고리 매핑
# ---------------------------------------------------------------------------
_CATEGORY_MAP = {
    "헌법": "헌법",
    "법률": "법률",
    "대통령령": "대통령령",
    "각령": "대통령령",
    "대통령긴급명령": "대통령령",
    "국가재건최고회의령": "대통령령",
    "국무원령": "대통령령",
    "총리령": "총리령",
    "군정법령": "역사적법령",
    "군정법률": "역사적법령",
    "조선총독부법률": "역사적법령",
    "조선총독부법령": "역사적법령",
    "입법회의규칙": "역사적법령",
}


def classify_law_type(law_type: str) -> str:
    if law_type in _CATEGORY_MAP:
        return _CATEGORY_MAP[law_type]
    if law_type.endswith("규칙"):
        return "규칙"
    return "부령"


def get_hierarchy(file_name: str) -> int:
    stem = Path(file_name).stem
    if stem in ("법률", "헌법", "법률(법률)"):
        return 1
    if stem.startswith("시행령") or stem in ("대통령령", "각령"):
        return 2
    return 3


# ---------------------------------------------------------------------------
# 스키마 생성
# ---------------------------------------------------------------------------
SCHEMA_SQL = """\
CREATE TABLE IF NOT EXISTS law_types (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS law_categories (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS law_groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS laws (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id        INTEGER NOT NULL REFERENCES law_groups(id),
    type_id         INTEGER NOT NULL REFERENCES law_types(id),
    category_code   TEXT REFERENCES law_categories(code),
    title           TEXT NOT NULL,
    mst             TEXT,
    law_id          TEXT,
    file_name       TEXT NOT NULL,
    hierarchy       INTEGER NOT NULL,
    department      TEXT,
    promulgate_date TEXT,
    promulgate_no   TEXT,
    enforce_date    TEXT,
    status          TEXT,
    source_url      TEXT,
    UNIQUE(group_id, file_name)
);

CREATE TABLE IF NOT EXISTS articles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    law_id        INTEGER NOT NULL REFERENCES laws(id),
    chapter       TEXT,
    article_no    TEXT,
    article_title TEXT,
    content       TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    article_no,
    article_title,
    content,
    content='articles',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS laws_fts USING fts5(
    title,
    department,
    content='laws',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS law_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    law_id          INTEGER NOT NULL REFERENCES laws(id),
    commit_hash     TEXT NOT NULL,
    commit_date     TEXT NOT NULL,
    amendment_type  TEXT,
    message         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_history_law_id ON law_history(law_id);

CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, article_no, article_title, content)
    VALUES (new.id, new.article_no, new.article_title, new.content);
END;

CREATE TRIGGER IF NOT EXISTS laws_ai AFTER INSERT ON laws BEGIN
    INSERT INTO laws_fts(rowid, title, department)
    VALUES (new.id, new.title, new.department);
END;
"""

# ---------------------------------------------------------------------------
# Frontmatter 파싱
# ---------------------------------------------------------------------------
_FRONTMATTER_RE = re.compile(r"\A---\n(.+?)\n---\n", re.DOTALL)


def parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    fm = yaml.safe_load(m.group(1)) or {}
    body = text[m.end():]
    return fm, body


# ---------------------------------------------------------------------------
# 조문 파싱
# ---------------------------------------------------------------------------
_ARTICLE_RE = re.compile(r"^##### (제\S+조(?:의\d+)?)\s*(?:\((.+?)\))?\s*$", re.MULTILINE)
_CHAPTER_RE = re.compile(r"^(#{1,2})\s+(.+)$", re.MULTILINE)
_BUCHIK_RE = re.compile(r"^## 부칙", re.MULTILINE)


def parse_articles(body: str) -> list[dict]:
    results = []

    buchik_match = _BUCHIK_RE.search(body)
    main_body = body[:buchik_match.start()] if buchik_match else body
    buchik_body = body[buchik_match.start():] if buchik_match else ""

    chapter_positions = []
    for m in _CHAPTER_RE.finditer(main_body):
        level = len(m.group(1))
        title = m.group(2).strip()
        if level == 1 and not re.match(r"제\d+편", title):
            continue
        chapter_positions.append((m.start(), title))

    article_matches = list(_ARTICLE_RE.finditer(main_body))

    def get_chapter_at(pos: int) -> str | None:
        current = None
        for cp, ct in chapter_positions:
            if cp < pos:
                current = ct
            else:
                break
        return current

    for i, m in enumerate(article_matches):
        start = m.end()
        end = article_matches[i + 1].start() if i + 1 < len(article_matches) else len(main_body)
        content_text = main_body[start:end].strip()
        for cp, _ in chapter_positions:
            if m.end() < cp < end:
                content_text = main_body[start:cp].strip()
                break

        results.append({
            "chapter": get_chapter_at(m.start()),
            "article_no": m.group(1),
            "article_title": m.group(2),
            "content": content_text,
        })

    if buchik_body.strip():
        results.append({
            "chapter": "부칙",
            "article_no": None,
            "article_title": None,
            "content": buchik_body.strip(),
        })

    return results


# ---------------------------------------------------------------------------
# Git 이력 수집
# ---------------------------------------------------------------------------
_AMEND_RE = re.compile(r"\((.+?)\)\s*$")


def _unquote_git_path(path: str) -> str:
    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1]
        parts = []
        i = 0
        while i < len(path):
            if path[i] == '\\' and i + 3 < len(path) and path[i + 1:i + 4].isdigit():
                parts.append(int(path[i + 1:i + 4], 8))
                i += 4
            else:
                parts.append(ord(path[i]))
                i += 1
        return bytes(parts).decode("utf-8")
    return path


def collect_git_history(repo_dir: Path, kr_subdir: str) -> dict[str, list[dict]]:
    """git log에서 kr/ 하위 파일별 변경 이력을 수집합니다."""
    result = subprocess.run(
        ["git", "log", "--format=%H|%aI|%s", "--name-only", "--", f"{kr_subdir}/"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    history: dict[str, list[dict]] = {}
    current_commit = None
    prefix = f"{kr_subdir}/"
    quoted_prefix = f'"{kr_subdir}/'

    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        if "|" in line and line.count("|") >= 2:
            parts = line.split("|", 2)
            current_commit = {
                "hash": parts[0],
                "date": parts[1],
                "message": parts[2],
            }
            m = _AMEND_RE.search(parts[2])
            current_commit["type"] = m.group(1) if m else ""
        elif current_commit and (line.startswith(prefix) or line.startswith(quoted_prefix)):
            decoded = _unquote_git_path(line)
            if decoded.endswith(".md"):
                # kr/폴더명/파일.md → 폴더명/파일.md 형태로 정규화
                history.setdefault(decoded, []).append(current_commit)

    return history


# ---------------------------------------------------------------------------
# 데이터베이스 구축
# ---------------------------------------------------------------------------
def build_database(kr_dir: Path, db_path: Path):
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_SQL)

    # 법령 분류 (44편) 초기 데이터
    for code, name in CATEGORIES.items():
        conn.execute("INSERT OR IGNORE INTO law_categories (code, name) VALUES (?, ?)", (code, name))
    conn.commit()

    type_cache: dict[str, int] = {}

    def get_type_id(law_type: str) -> int:
        if law_type not in type_cache:
            category = classify_law_type(law_type)
            conn.execute(
                "INSERT OR IGNORE INTO law_types (name, category) VALUES (?, ?)",
                (law_type, category),
            )
            row = conn.execute(
                "SELECT id FROM law_types WHERE name = ?", (law_type,)
            ).fetchone()
            type_cache[law_type] = row[0]
        return type_cache[law_type]

    folders = sorted(p for p in kr_dir.iterdir() if p.is_dir())
    total = len(folders)

    for idx, folder in enumerate(folders, 1):
        folder_name = folder.name
        conn.execute(
            "INSERT INTO law_groups (folder_name) VALUES (?)", (folder_name,)
        )
        group_id = conn.execute(
            "SELECT id FROM law_groups WHERE folder_name = ?", (folder_name,)
        ).fetchone()[0]

        md_files = sorted(folder.glob("*.md"))
        for md_file in md_files:
            text = md_file.read_text(encoding="utf-8")
            fm, body = parse_frontmatter(text)

            if not fm:
                continue

            title = fm.get("제목", "")
            law_type = fm.get("법령구분", "")
            if not law_type:
                continue

            type_id = get_type_id(law_type)
            department_list = fm.get("소관부처", [])
            department = ", ".join(department_list) if isinstance(department_list, list) else str(department_list)

            cat_result = classify_law(title, department)
            category_code = cat_result[0] if cat_result else None

            conn.execute(
                """INSERT INTO laws
                   (group_id, type_id, category_code, title, mst, law_id, file_name, hierarchy,
                    department, promulgate_date, promulgate_no, enforce_date, status, source_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    group_id,
                    type_id,
                    category_code,
                    title,
                    str(fm.get("법령MST", "")),
                    str(fm.get("법령ID", "")),
                    md_file.name,
                    get_hierarchy(md_file.name),
                    department,
                    str(fm.get("공포일자", "")),
                    str(fm.get("공포번호", "")),
                    str(fm.get("시행일자", "")),
                    fm.get("상태", ""),
                    fm.get("출처", ""),
                ),
            )
            law_row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            articles = parse_articles(body)
            for art in articles:
                conn.execute(
                    """INSERT INTO articles (law_id, chapter, article_no, article_title, content)
                       VALUES (?, ?, ?, ?, ?)""",
                    (law_row_id, art["chapter"], art["article_no"], art["article_title"], art["content"]),
                )

        if idx % 500 == 0 or idx == total:
            conn.commit()
            print(f"  [{idx}/{total}] {folder_name}")

    conn.commit()

    # --- Git 이력 수집 ---
    # kr_dir의 부모가 git 저장소인지 확인
    repo_dir = kr_dir.parent
    kr_subdir = kr_dir.name
    git_dir = repo_dir / ".git"
    if git_dir.exists():
        print("\n  Git 이력 수집 중...")
        git_history = collect_git_history(repo_dir, kr_subdir)

        file_to_law_id: dict[str, int] = {}
        for row in conn.execute(
            "SELECT l.id, g.folder_name, l.file_name FROM laws l JOIN law_groups g ON g.id = l.group_id"
        ):
            path = f"{kr_subdir}/{row[1]}/{row[2]}"
            file_to_law_id[path] = row[0]

        history_count = 0
        for file_path, commits in git_history.items():
            law_row_id = file_to_law_id.get(file_path)
            if not law_row_id:
                continue
            for c in commits:
                conn.execute(
                    "INSERT INTO law_history (law_id, commit_hash, commit_date, amendment_type, message) VALUES (?, ?, ?, ?, ?)",
                    (law_row_id, c["hash"], c["date"], c["type"], c["message"]),
                )
                history_count += 1

        conn.commit()
        print(f"  이력 {history_count:,}건 저장 완료")
    else:
        print(f"\n  Git 저장소를 찾을 수 없어 이력 수집을 건너뜁니다: {repo_dir}")

    # 통계 출력
    stats = {
        "law_types": conn.execute("SELECT COUNT(*) FROM law_types").fetchone()[0],
        "law_groups": conn.execute("SELECT COUNT(*) FROM law_groups").fetchone()[0],
        "laws": conn.execute("SELECT COUNT(*) FROM laws").fetchone()[0],
        "articles": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
        "law_history": conn.execute("SELECT COUNT(*) FROM law_history").fetchone()[0],
    }
    conn.close()

    print(f"\n완료: {db_path}")
    for k, v in stats.items():
        print(f"  {k}: {v:,}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="법령 데이터를 SQLite FTS5 DB로 구축합니다.")
    parser.add_argument(
        "--data", required=True, type=Path,
        help="legalize-kr 저장소의 kr 폴더 경로 (예: D:/OpenSource/legalize-kr/kr)",
    )
    parser.add_argument(
        "--out", type=Path, default=Path(__file__).parent / "laws.db",
        help="출력 DB 파일 경로 (기본값: ./laws.db)",
    )
    args = parser.parse_args()

    kr_dir = args.data.resolve()
    if not kr_dir.is_dir():
        print(f"오류: 데이터 폴더를 찾을 수 없습니다: {kr_dir}", file=sys.stderr)
        sys.exit(1)

    db_path = args.out.resolve()
    print(f"데이터: {kr_dir}")
    print(f"출력:   {db_path}\n")
    build_database(kr_dir, db_path)


if __name__ == "__main__":
    main()
