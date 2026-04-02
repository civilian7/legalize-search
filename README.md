# legalize-search

[legalize-kr](https://github.com/legalize-kr/legalize-kr) 법령 데이터를 SQLite FTS5 전문검색 데이터베이스로 구축하고, 웹 기반 검색 인터페이스를 제공합니다.

## 빠른 시작

```bash
# 1. 법령 데이터 클론
git clone https://github.com/legalize-kr/legalize-kr.git

# 2. 의존성 설치
pip install pyyaml flask

# 3. DB 구축
python build_db.py --data ./legalize-kr/kr

# 4. 검색 서버 실행
python search_app.py
# → http://localhost:8080 에서 검색
```

## 요구사항

- Python 3.12+
- PyYAML
- Flask

## 프로젝트 구조

```
legalize-search/
  build_db.py       # 법령 데이터 → SQLite DB 빌더
  search_app.py     # Flask 검색 서버
  web/
    index.html      # 검색 프론트엔드 (단일 파일, CSS/JS 인라인)
  laws.db           # 빌드된 DB (git 추적 대상 아님)
```

## CLI 옵션

### build_db.py

```
python build_db.py --data <경로> [--out <DB 파일>]

  --data    legalize-kr 저장소의 kr/ 폴더 경로 (필수)
  --out     출력 DB 파일 (기본값: ./laws.db)
```

### search_app.py

```
python search_app.py [--db <DB 파일>] [--port <포트>] [--no-browser]

  --db          DB 파일 경로 (기본값: ./laws.db)
  --port        서버 포트 (기본값: 8080)
  --no-browser  브라우저 자동 열기 비활성화
```
