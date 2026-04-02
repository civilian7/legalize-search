# 데이터베이스 스키마

## ER 다이어그램

```
law_types 1──< law_groups 1──< laws 1──< articles
                                  │           │
                                  │      articles_fts (FTS5)
                                  │
                              laws_fts (FTS5)
                                  │
                              law_history
```

## 테이블

### law_types

법령의 종류를 분류합니다. `name`은 원본 법령구분 값, `category`는 상위 분류입니다.

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER PK | |
| name | TEXT UNIQUE | 법령구분 원본값 (예: 국토교통부령) |
| category | TEXT | 상위 분류 |

**category 값:**

| 카테고리 | 포함되는 법령구분 | 건수 |
|----------|------------------|------|
| 부령 | OO부령 (국토교통부령, 법무부령 등 60여 종) | ~2,600 |
| 대통령령 | 대통령령, 각령, 대통령긴급명령, 국가재건최고회의령, 국무원령 | ~2,000 |
| 법률 | 법률 | ~1,700 |
| 규칙 | 대법원규칙, 헌법재판소규칙, 선거관리위원회규칙, 국회규칙, 감사원규칙 | ~400 |
| 총리령 | 총리령 | ~160 |
| 역사적법령 | 군정법령, 군정법률, 조선총독부법률, 조선총독부법령, 입법회의규칙 | ~17 |
| 헌법 | 헌법 | 1 |

### law_groups

관련 법령을 묶는 그룹입니다. legalize-kr의 폴더 1개 = 그룹 1개.

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER PK | |
| folder_name | TEXT UNIQUE | 폴더명 (예: 근로기준법) |

예시: `근로기준법` 그룹에는 법률, 시행령, 시행규칙이 포함됩니다.

### laws

개별 법령 파일 1개 = 레코드 1개. YAML frontmatter에서 추출합니다.

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER PK | |
| group_id | INTEGER FK | law_groups 참조 |
| type_id | INTEGER FK | law_types 참조 |
| title | TEXT | 법령 제목 |
| mst | TEXT | 법령MST (고유 식별자) |
| law_id | TEXT | 법령ID |
| file_name | TEXT | 원본 파일명 (법률.md 등) |
| hierarchy | INTEGER | 법적 위계 (1=법률, 2=시행령, 3=시행규칙) |
| department | TEXT | 소관부처 (콤마 구분) |
| promulgate_date | TEXT | 공포일자 (YYYY-MM-DD) |
| promulgate_no | TEXT | 공포번호 |
| enforce_date | TEXT | 시행일자 (YYYY-MM-DD) |
| status | TEXT | 상태 (시행/폐지) |
| source_url | TEXT | 법령정보센터 URL |

**hierarchy 결정 규칙:**
- 1: 법률.md, 헌법.md
- 2: 시행령*.md, 대통령령.md
- 3: 그 외 (시행규칙, 부령, 규칙 등)

**UNIQUE 제약:** `(group_id, file_name)` — 같은 그룹 내 파일명 중복 방지.

### articles

조문 단위 레코드. `##### 제N조` 패턴으로 분리합니다.

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER PK | |
| law_id | INTEGER FK | laws 참조 |
| chapter | TEXT | 소속 장/편 (예: 제1장 총칙) |
| article_no | TEXT | 조 번호 (예: 제1조, 제1조의2) |
| article_title | TEXT | 조 제목 (예: 목적) |
| content | TEXT | 조문 전문 |

**파싱 규칙:**
- `#` 또는 `##`으로 시작하는 줄 → chapter 갱신 (단, 법령 제목은 제외)
- `##### 제N조 (제목)` → 새 조문 시작
- `## 부칙` 이하 → chapter="부칙"인 단일 레코드로 저장

### law_history

Git 커밋에서 추출한 법령 개정 이력입니다.

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER PK | |
| law_id | INTEGER FK | laws 참조 |
| commit_hash | TEXT | Git SHA |
| commit_date | TEXT | 커밋 날짜 (= 공포일자) |
| amendment_type | TEXT | 개정 유형 |
| message | TEXT | 커밋 메시지 전문 |

**amendment_type 값:**

| 유형 | 건수 | 설명 |
|------|------|------|
| 일부개정 | ~40,700 | 일부 조문 변경 |
| 타법개정 | ~36,300 | 다른 법률 개정에 따른 연쇄 변경 |
| 제정 | ~3,000 | 최초 제정 |
| 전부개정 | ~1,400 | 전면 재작성 |
| 폐지 | ~8 | 법령 폐지 |

## FTS5 가상 테이블

### articles_fts

조문 전문검색용. `articles` 테이블과 동기화됩니다.

```sql
CREATE VIRTUAL TABLE articles_fts USING fts5(
    article_no,       -- 조 번호
    article_title,    -- 조 제목
    content,          -- 조문 전문
    content='articles',
    content_rowid='id',
    tokenize='unicode61'
);
```

### laws_fts

법령 제목/부처 검색용. `laws` 테이블과 동기화됩니다.

```sql
CREATE VIRTUAL TABLE laws_fts USING fts5(
    title,            -- 법령 제목
    department,       -- 소관부처
    content='laws',
    content_rowid='id',
    tokenize='unicode61'
);
```

### 동기화 트리거

`articles`와 `laws`에 INSERT가 발생하면 자동으로 FTS 테이블에 반영됩니다.

```sql
CREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, article_no, article_title, content)
    VALUES (new.id, new.article_no, new.article_title, new.content);
END;

CREATE TRIGGER laws_ai AFTER INSERT ON laws BEGIN
    INSERT INTO laws_fts(rowid, title, department)
    VALUES (new.id, new.title, new.department);
END;
```

## 데이터 규모 (2026-04 기준)

| 테이블 | 레코드 수 |
|--------|----------|
| law_types | 70 |
| law_groups | 3,037 |
| laws | 6,884 |
| articles | 250,186 |
| law_history | 81,536 |
| **DB 크기** | **~473 MB** |
