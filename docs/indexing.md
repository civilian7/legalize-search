# 데이터 인덱싱

`build_db.py`가 legalize-kr의 Markdown 파일을 파싱하여 SQLite DB를 구축하는 과정을 설명합니다.

## 실행

```bash
python build_db.py --data /path/to/legalize-kr/kr
python build_db.py --data /path/to/legalize-kr/kr --out custom.db
```

## 처리 단계

### 1단계: 폴더 순회

`kr/` 하위 디렉토리를 알파벳 순으로 순회합니다. 각 디렉토리가 하나의 `law_groups` 레코드가 됩니다.

```
kr/
  근로기준법/        → law_groups: folder_name="근로기준법"
    법률.md          → laws: file_name="법률.md", hierarchy=1
    시행령.md        → laws: file_name="시행령.md", hierarchy=2
    시행규칙.md      → laws: file_name="시행규칙.md", hierarchy=3
```

### 2단계: YAML Frontmatter 파싱

각 `.md` 파일의 상단 `---` 구분자 사이에 있는 YAML을 파싱합니다.

```yaml
---
제목: 근로기준법
법령MST: 284321
법령ID: "001020"
법령구분: 법률
소관부처:
  - 고용노동부
공포일자: '2024-10-22'
공포번호: '20479'
시행일자: '2025-10-23'
상태: 시행
출처: https://www.law.go.kr/법령/근로기준법
---
```

추출된 필드는 `laws` 테이블에 저장됩니다. `법령구분` 값은 `law_types` 테이블에서 카테고리로 분류됩니다.

### 3단계: 조문 분리

Frontmatter 아래의 Markdown 본문을 조문 단위로 분리합니다.

**Markdown 구조:**

```markdown
# 근로기준법                    ← 법령 제목 (무시)

## 제1장 총칙                   ← chapter = "제1장 총칙"

##### 제1조 (목적)              ← article_no="제1조", article_title="목적"

이 법은 헌법에 따라 근로조건의    ← content (다음 ##### 까지)
기준을 정함으로써...

##### 제2조 (정의)              ← 새 조문 시작

## 제2장 근로계약                ← chapter 갱신

##### 제15조 (이 법을 위반한 근로계약)

...

## 부칙                         ← 부칙 이하는 단일 레코드로 저장
```

**파싱 규칙:**

| Markdown 패턴 | 처리 |
|---------------|------|
| `# 제N편 ...` | chapter 갱신 (편) |
| `## 제N장 ...` | chapter 갱신 (장) |
| `# 법령명` | 무시 (법령 제목) |
| `##### 제N조 (제목)` | 새 articles 레코드 시작 |
| `##### 제N조의M (제목)` | 새 articles 레코드 시작 (부칙조항) |
| `## 부칙` | 이하 전체를 chapter="부칙"인 단일 레코드로 저장 |

**조문 번호 정규식:**

```
^##### (제\S+조(?:의\d+)?)\s*(?:\((.+?)\))?\s*$
```

매치 예시:
- `##### 제1조 (목적)` → article_no=`제1조`, article_title=`목적`
- `##### 제10조의2 (특례)` → article_no=`제10조의2`, article_title=`특례`
- `##### 제3조` → article_no=`제3조`, article_title=`null`

### 4단계: Git 이력 수집

데이터 폴더의 부모 디렉토리에 `.git/`이 존재하면 `git log`를 실행하여 파일별 개정 이력을 수집합니다.

```bash
git log --format="%H|%aI|%s" --name-only -- kr/
```

**출력 파싱:**

```
f0e419a4...|2026-03-17T12:00:00+09:00|법률: 민법 (일부개정)

"kr/\353\257\274\353\262\225/\353\262\225\353\245\240.md"
```

- 커밋 메시지에서 `(일부개정)` 등 괄호 안의 개정 유형을 추출
- Git이 비ASCII 파일명을 `\NNN` 형태(octal escape)로 출력하므로 디코딩 처리
- 파일 경로를 `laws` 테이블의 `(group_id, file_name)`과 매핑하여 `law_history`에 저장

**Git 저장소가 없는 경우:** 이력 수집을 건너뛰고, `law_history` 테이블은 비어 있게 됩니다.

### 5단계: FTS5 인덱스 구축

`articles`와 `laws` 테이블에 INSERT가 발생할 때마다 트리거가 FTS5 가상 테이블에 자동으로 데이터를 복제합니다. 별도의 인덱싱 단계가 필요하지 않습니다.

**토크나이저:** `unicode61` — Unicode 텍스트를 단어 경계로 분리합니다. 한글은 글자 단위가 아닌 공백/구두점 기준으로 분리되므로, `개인정보`는 하나의 토큰으로 처리됩니다.

## 성능

| 항목 | 수치 |
|------|------|
| 입력 파일 | 6,884개 (.md) |
| 전체 빌드 시간 | ~2분 (Git 이력 포함) |
| 출력 DB 크기 | ~473 MB |
| Git 이력 | ~81,500건 |

## 재빌드

데이터가 업데이트되면 (legalize-kr에서 `git pull`) DB를 재빌드합니다:

```bash
python build_db.py --data /path/to/legalize-kr/kr
```

기존 DB 파일은 자동으로 삭제되고 새로 생성됩니다.
