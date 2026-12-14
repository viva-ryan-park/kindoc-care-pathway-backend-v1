# 센터 처음 데이터 넣기

기존 서비스(adoc-backend) 운영 DB 의 센터 데이터를 Pathway DB(개발·QA·운영)에 **환경마다 한 번** 넣는 순서다.
담당자가 직접 실행한다. 운영 데이터는 저장소에 넣지 않는다 (마이그레이션은 빈 테이블만 만든다).

로컬과 테스트는 운영 데이터를 쓰지 않는다. `tests/factories/checkup_centers.py` 의 함수로 만든다.

## 넣는 테이블과 차례

외래키 때문에 이 차례를 지킨다. 세 테이블 모두 **기존 id 를 그대로** 넣는다 (센터·병원대분류 번호가 기존과 같아야 한다).

| 차례 | 테이블 | 방법 |
|---|---|---|
| 1 | `hospital_categories` (병원규모) | 담당자가 기존 값을 보고 직접 넣는다 |
| 2 | `center_groups` (병원대분류) | 기존 테이블 데이터를 그대로 넣는다 (칸이 같다) |
| 3 | `checkup_centers` (센터) | 기존 테이블에서 Pathway 칸만 골라 넣는다 (칸이 다르다) |

## 0. 준비

1. Pathway DB 에 마이그레이션을 끝까지 적용한다 (`make migrate`, 운영은 배포 절차). 세 테이블이 비어 있어야 한다.
2. 기존 운영 DB 는 **읽기만** 한다. 아래 SQL 가운데 "기존 DB" 라고 적은 것만 기존 DB 에서 실행한다.

## 1. 병원규모 (`hospital_categories`)

기존 DB 에서 값을 본다.

```sql
-- 기존 DB
SELECT id, created_at, updated_at, node_code, name, description, code, sort
FROM hospital_categories ORDER BY id;
```

Pathway DB 에 같은 id 로 넣는다. 칸 이름과 형식이 기존과 같다.

```sql
-- Pathway DB (값은 위 결과로 채운다)
INSERT INTO hospital_categories (id, created_at, updated_at, node_code, name, description, code, sort)
VALUES (1, '2021-01-01 00:00:00', '2021-01-01 00:00:00', 100, '종합병원', '', 'A', 1);
```

## 2. 병원대분류 (`center_groups`)

칸이 기존과 같으므로 데이터만 뽑아 그대로 넣는다.

```bash
# 기존 DB
mysqldump --no-create-info --complete-insert --skip-triggers <기존 DB 이름> center_groups > center_groups.sql
# Pathway DB
mysql <Pathway DB 이름> < center_groups.sql
```

## 3. 센터 (`checkup_centers`)

Pathway 의 `checkup_centers` 는 기존 테이블 가운데 병원 등록 '기본정보' 칸만 가진다.
기존 데이터를 임시 테이블에 그대로 받은 뒤 필요한 칸만 옮기고 임시 테이블을 지운다.

```bash
# 기존 DB: 테이블 정의와 데이터를 함께 뽑는다
mysqldump --complete-insert --skip-triggers <기존 DB 이름> checkup_centers > checkup_centers_full.sql
```

`checkup_centers_full.sql` 안의 테이블 이름 `checkup_centers` 를 모두 `legacy_checkup_centers` 로 바꾼다
(우리 테이블을 덮어쓰지 않게 하려는 것이다). 외래키 제약 줄(`CONSTRAINT ... FOREIGN KEY`)은 지운다.
가리키는 테이블(지역, 그룹 등)이 Pathway DB 에 없거나 달라서 걸리기 때문이다.

```bash
# Pathway DB
mysql <Pathway DB 이름> < checkup_centers_full.sql
```

```sql
-- Pathway DB
INSERT INTO checkup_centers
    (id, created_at, updated_at, code, name_kor, group_id, hospital_category_id,
     tel, address_full, address_jibun, is_operation)
SELECT id, created_at, updated_at, code, name_kor, group_id, hospital_category_id,
       tel, address_full, address_jibun, is_operation
FROM legacy_checkup_centers;

DROP TABLE legacy_checkup_centers;
```

`INSERT ... SELECT` 가 외래키 오류로 실패하면 1·2 단계에서 빠진 병원규모·병원대분류가 있는 것이다.
빠진 값을 넣고 다시 실행한다.

## 4. 확인

건수를 기존 DB 와 비교한다. 세 값이 모두 같아야 한다.

```sql
-- 기존 DB 와 Pathway DB 에서 각각
SELECT
    (SELECT COUNT(*) FROM hospital_categories) AS hospital_category_count,
    (SELECT COUNT(*) FROM center_groups)       AS center_group_count,
    (SELECT COUNT(*) FROM checkup_centers)     AS center_count;
```

운영하지 않는 센터 목록을 뽑아 담당자가 본다.
Pathway 에서 운영 여부가 꺼진 센터는 병원 담당자의 데이터 범위에서 빠지고 그 센터로 데이터를 넣을 수 없다.
Pathway 에서 써야 할 센터가 있으면 관리자 화면에서 켠다.

```sql
-- Pathway DB
SELECT id, code, name_kor FROM checkup_centers WHERE is_operation = 0 ORDER BY name_kor;
```
