# ERP 조회 도구 (읽기 전용)

DaeaH ERP DB를 **조회만** 하는 도구입니다. 수주, 발주, 입고, 재고를 명령 한 줄로 찾고, 엑셀로도 저장할 수 있습니다.

## 1. 처음 한 번만 설정

1. **업체나 IT 담당자에게 조회 전용 DB 계정을 받습니다.** 권한은 `db_datareader`만 있으면 됩니다.
2. **PowerShell에서 계정을 Windows 자격 증명 관리자에 저장합니다.** 비밀번호는 입력 창에 직접 입력하세요.
   ```powershell
   cmdkey /generic:DaeaH_ERP_RO /user:<받은계정> /pass
   ```
3. **연결을 확인합니다.**
   ```powershell
   C:\DaeaH\tools\erp\erp.cmd check
   ```
   연결이 성공하고, 권한이 `쓰기=False`로 나오면 정상입니다.

- 서버 주소와 DB 이름은 `C:\DaeaH\wowERP.ini`에서 자동으로 읽습니다.
- 비밀번호는 이 도구가 화면이나 파일에 출력하지 않습니다.
- 저장한 계정을 지우려면 `cmdkey /delete:DaeaH_ERP_RO`를 실행하세요.

## 2. 자주 쓰는 조회

| 하고 싶은 일 | 명령 |
|---|---|
| PO 진행 상황 (수주 → 발주 → 입고) | `erp po F5DTP261210-001` (`%261210%`처럼 여러 건도 가능) |
| 수주 미납 | `erp backlog --cust 1010 --due 1231` |
| 특정 메이커에 연결된 미납 | `erp backlog --maker 연호` |
| 메이커 발주 미입고 (출하요청 기초) | `erp open-po --maker KET --due 1220` |
| 품목 찾기 + 재고 | `erp item 25045` |
| 기간별 입고 내역 | `erp receipts 1201 1209 --maker 연호` |
| 거래처·업체코드 찾기 | `erp cust 번영` |
| 화면 ID ↔ 메뉴 이름 | `erp menu sda` |
| 직접 SQL (SELECT만) | `erp sql "SELECT TOP 10 * FROM SCA020T"` |
| 테이블 / 컬럼 보기 | `erp tables SCA` / `erp cols SCA020T` |

**공통 옵션**
- `--out 결과.xlsx`: 엑셀(.xlsx) 또는 .csv로 저장합니다.
- `--max 5000`: 최대 행 수를 바꿉니다. 기본은 2000행입니다.
- `--show-sql`: DB에 접속하지 않고 실행할 SQL만 보여줍니다.

날짜는 `20261231`, `2026-12-31`, `1231`(올해) 형식을 모두 받습니다.

## 3. 안전장치
- `SELECT` 또는 `WITH`로 시작하는 한 문장만 실행합니다. `INSERT`, `UPDATE`, `DELETE`, `EXEC`, `SELECT … INTO` 등은 실행 전에 거부합니다.
- 실행이 끝나면 매번 `ROLLBACK`합니다.
- ERP 사용자의 작업을 막지 않도록 잠금 없이 읽습니다(`READ UNCOMMITTED`, ERP 화면과 같은 방식).
- 가장 확실한 안전장치는 **계정 자체에 쓰기 권한이 없는 것**입니다. `check` 명령이 이 권한을 확인해 줍니다.

## 4. 처음 연결한 뒤 확인할 것 ([검증 필요])
조회문은 ERP 프로그램 파일에서 추출한 테이블과 컬럼으로 만들었습니다. 첫 연결 때 아래를 확인하고 `queries.py`를 고치면 됩니다.

- `erp cols SCA020T`, `MDA020T`, `MJA010T`: 컬럼 이름이 맞는지
- `backlog`: 마감된 수주를 `ORD_STATUS`로 빼야 하는지
- `receipts`: `TRANS_KIND = '1'`이 입고가 맞는지
- `erp menu`: 화면 ID와 실제 메뉴 이름
