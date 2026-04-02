# 아키텍처

## 시스템 구성

```
legalize-kr (Git 저장소)         legalize-search
┌──────────────────────┐        ┌──────────────────────────────────────┐
│ kr/                  │        │                                      │
│   민법/              │ ──────>│ build_db.py ──> laws.db (SQLite)     │
│     법률.md          │  파싱  │                    │                  │
│     시행령.md        │        │              search_app.py (Flask)    │
│   ...                │        │                    │                  │
│                      │        │              web/index.html           │
│ .git/ (개정 이력)    │ ──────>│   (law_history 테이블)               │
└──────────────────────┘  git   └──────────────────────────────────────┘
                          log            │
                                    http://localhost:8080
                                         │
                                    ┌────┴────┐
                                    │ 브라우저  │
                                    └─────────┘
```

legalize-kr 저장소는 읽기 전용으로 참조합니다. 데이터 변환(파싱, 인덱싱)과 검색 서비스는 legalize-search에서 독립적으로 수행합니다.

## 데이터 흐름

1. **build_db.py**가 `kr/` 폴더의 Markdown 파일을 순회
2. 각 파일에서 YAML frontmatter(메타데이터)와 Markdown 본문(조문)을 분리
3. 조문을 `##### 제N조` 패턴으로 개별 레코드로 분리
4. Git 이력(`git log`)에서 파일별 개정 이력을 수집
5. 모든 데이터를 SQLite DB에 저장하고 FTS5 인덱스를 구축
6. **search_app.py**가 DB를 열고 REST API로 검색 기능을 제공
7. **web/index.html**이 API를 호출하여 검색 UI를 렌더링
