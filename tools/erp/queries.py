"""자주 쓰는 ERP 조회 모음.

테이블/컬럼은 ERP 프로그램(.pbd)에서 추출한 것입니다. 실제 DB에 처음 연결하면
`erp cols <테이블>` 로 컬럼을 확인하고, 다른 부분은 여기서 고칩니다.
[검증 필요] 표시는 값의 의미를 아직 확인하지 못한 부분입니다.
"""
from __future__ import annotations

import datetime as dt


def _like(s: str) -> str:
    s = s.strip()
    return s if "%" in s else f"%{s}%"


def _date(s: str) -> dt.date:
    s = s.replace("-", "").replace(".", "").replace("/", "")
    if len(s) == 4:  # MMDD -> 올해
        s = f"{dt.date.today().year}{s}"
    return dt.datetime.strptime(s, "%Y%m%d").date()


# ---------------------------------------------------------------- 조회 SQL
def q_po(a):
    """태국 PO 번호로 수주 → 연결 발주 → 입고 진행 상황."""
    sql = """
SELECT ISNULL(D.PO_NO, H.PO_NO)          AS PO번호,
       D.ORD_NO                          AS 수주번호,
       D.ORD_SEQ                         AS 순번,
       H.CUST_CD                         AS 수주처,
       D.ITEM_CD                         AS 품목코드,
       I.ITEM_NM                         AS 품명,
       D.DVRY_DT                         AS 납기,
       D.ORD_QTY                         AS 수주수량,
       D.OUT_QTY                         AS 출고수량,
       D.ORD_QTY - ISNULL(D.OUT_QTY,0)   AS 미납수량,
       D.ORD_STATUS                      AS 수주상태,
       Z.PUR_NO                          AS 발주번호,
       MC.CUST_NM                        AS 발주처,
       P.PUR_QTY                         AS 발주수량,
       P.IN_QTY                          AS 입고수량,
       P.PUR_QTY - ISNULL(P.IN_QTY,0)    AS 미입고수량,
       P.DVRY_DT                         AS 발주납기
FROM SCA020T D (NOLOCK)
JOIN SCA010T H (NOLOCK) ON H.ORG_CD = D.ORG_CD AND H.ORD_NO = D.ORD_NO
LEFT JOIN BAA010T I (NOLOCK) ON I.ORG_CD = D.ORG_CD AND I.ITEM_CD = D.ITEM_CD
LEFT JOIN SCZ010T Z (NOLOCK) ON Z.ORG_CD = D.ORG_CD AND Z.ORD_NO = D.ORD_NO AND Z.ORD_SEQ = D.ORD_SEQ
LEFT JOIN MDA020T P (NOLOCK) ON P.ORG_CD = Z.PUR_ORG_CD AND P.PUR_NO = Z.PUR_NO AND P.PUR_SEQ = Z.PUR_SEQ
LEFT JOIN MDA010T PH (NOLOCK) ON PH.ORG_CD = P.ORG_CD AND PH.PUR_NO = P.PUR_NO
LEFT JOIN BBA010T MC (NOLOCK) ON MC.CUST_CD = PH.CUST_CD
WHERE ISNULL(D.PO_NO, H.PO_NO) LIKE ?
ORDER BY 1, D.ORD_NO, D.ORD_SEQ
"""
    return sql, [_like(a.po_no)]


def q_backlog(a):
    """수주 미납 (수주수량 - 출고수량 > 0). [검증 필요] 마감된 수주를 ORD_STATUS로 걸러야 할 수 있음."""
    where, params = ["D.ORD_QTY - ISNULL(D.OUT_QTY,0) > 0"], []
    if a.cust:
        where.append("(H.CUST_CD = ? OR C.CUST_NM LIKE ?)")
        params += [a.cust, _like(a.cust)]
    if a.item:
        where.append("(D.ITEM_CD LIKE ? OR I.ITEM_NM LIKE ?)")
        params += [_like(a.item), _like(a.item)]
    if a.maker:
        where.append("""EXISTS (SELECT 1 FROM SCZ010T Z (NOLOCK)
              JOIN MDA010T PH (NOLOCK) ON PH.ORG_CD = Z.PUR_ORG_CD AND PH.PUR_NO = Z.PUR_NO
              JOIN BBA010T MC (NOLOCK) ON MC.CUST_CD = PH.CUST_CD
             WHERE Z.ORG_CD = D.ORG_CD AND Z.ORD_NO = D.ORD_NO AND Z.ORD_SEQ = D.ORD_SEQ
               AND MC.CUST_NM LIKE ?)""")
        params.append(_like(a.maker))
    if a.due:
        where.append("D.DVRY_DT <= ?")
        params.append(_date(a.due))
    sql = f"""
SELECT H.CUST_CD                        AS 수주처코드,
       C.CUST_NM                        AS 수주처,
       ISNULL(D.PO_NO, H.PO_NO)         AS PO번호,
       D.ITEM_CD                        AS 품목코드,
       I.ITEM_NM                        AS 품명,
       D.DVRY_DT                        AS 납기,
       D.ORD_QTY                        AS 수주수량,
       D.OUT_QTY                        AS 출고수량,
       D.ORD_QTY - ISNULL(D.OUT_QTY,0)  AS 미납수량,
       D.ORD_STATUS                     AS 수주상태
FROM SCA020T D (NOLOCK)
JOIN SCA010T H (NOLOCK) ON H.ORG_CD = D.ORG_CD AND H.ORD_NO = D.ORD_NO
LEFT JOIN BBA010T C (NOLOCK) ON C.CUST_CD = H.CUST_CD
LEFT JOIN BAA010T I (NOLOCK) ON I.ORG_CD = D.ORG_CD AND I.ITEM_CD = D.ITEM_CD
WHERE {' AND '.join(where)}
ORDER BY D.DVRY_DT, D.ITEM_CD
"""
    return sql, params


def q_open_po(a):
    """메이커별 발주 미입고 (출하요청서 기초 자료)."""
    where, params = ["P.PUR_QTY - ISNULL(P.IN_QTY,0) > 0"], []
    if a.maker:
        where.append("(PH.CUST_CD = ? OR MC.CUST_NM LIKE ?)")
        params += [a.maker, _like(a.maker)]
    if a.item:
        where.append("(P.ITEM_CD LIKE ? OR I.ITEM_NM LIKE ?)")
        params += [_like(a.item), _like(a.item)]
    if a.due:
        where.append("P.DVRY_DT <= ?")
        params.append(_date(a.due))
    sql = f"""
SELECT MC.CUST_NM                        AS 발주처,
       P.PUR_NO                          AS 발주번호,
       P.PUR_SEQ                         AS 순번,
       PH.PUR_DT                         AS 발주일,
       P.ITEM_CD                         AS 품목코드,
       I.ITEM_NM                         AS 품명,
       P.DVRY_DT                         AS 납기,
       P.PUR_QTY                         AS 발주수량,
       P.IN_QTY                          AS 입고수량,
       P.PUR_QTY - ISNULL(P.IN_QTY,0)    AS 미입고수량,
       P.PUR_STATUS                      AS 발주상태
FROM MDA020T P (NOLOCK)
JOIN MDA010T PH (NOLOCK) ON PH.ORG_CD = P.ORG_CD AND PH.PUR_NO = P.PUR_NO
LEFT JOIN BBA010T MC (NOLOCK) ON MC.CUST_CD = PH.CUST_CD
LEFT JOIN BAA010T I (NOLOCK) ON I.ORG_CD = P.ORG_CD AND I.ITEM_CD = P.ITEM_CD
WHERE {' AND '.join(where)}
ORDER BY MC.CUST_NM, P.DVRY_DT, P.ITEM_CD
"""
    return sql, params


def q_item(a):
    """품목 찾기 + 창고별 재고."""
    sql = """
SELECT I.ITEM_CD      AS 품목코드,
       I.ITEM_NM      AS 품명,
       I.ITEM_SPEC    AS 규격,
       I.INV_UNIT     AS 단위,
       V.WH_CD        AS 창고,
       V.INV_QTY      AS 재고수량
FROM BAA010T I (NOLOCK)
LEFT JOIN INV010T V (NOLOCK) ON V.ORG_CD = I.ORG_CD AND V.ITEM_CD = I.ITEM_CD
WHERE I.ITEM_CD LIKE ? OR I.ITEM_NM LIKE ?
ORDER BY I.ITEM_CD, V.WH_CD
"""
    return sql, [_like(a.keyword), _like(a.keyword)]


def q_receipts(a):
    """기간별 자재 수불 (기본: 입고). [검증 필요] TRANS_KIND '1' = 입고 (입고 화면 mha010의 채번 SQL 기준)."""
    where = ["M.TRANS_KIND = ?", "M.TRANS_DT >= ?", "M.TRANS_DT < ?"]
    start = _date(a.date_from)
    end = _date(a.date_to) if a.date_to else start
    params = [a.kind, start, end + dt.timedelta(days=1)]
    if a.maker:
        where.append("(M.TRANS_CD = ? OR C.CUST_NM LIKE ?)")
        params += [a.maker, _like(a.maker)]
    if a.item:
        where.append("(M.ITEM_CD LIKE ? OR I.ITEM_NM LIKE ?)")
        params += [_like(a.item), _like(a.item)]
    sql = f"""
SELECT M.TRANS_DT      AS 일자,
       M.TRANS_NO      AS 수불번호,
       M.TRANS_SEQ     AS 순번,
       C.CUST_NM       AS 거래처,
       M.ITEM_CD       AS 품목코드,
       I.ITEM_NM       AS 품명,
       M.TRANS_QTY     AS 수량,
       M.WH_CD         AS 창고,
       M.TRANS_TYPE    AS 수불유형
FROM MJA010T M (NOLOCK)
LEFT JOIN BBA010T C (NOLOCK) ON C.CUST_CD = M.TRANS_CD
LEFT JOIN BAA010T I (NOLOCK) ON I.ORG_CD = M.ORG_CD AND I.ITEM_CD = M.ITEM_CD
WHERE {' AND '.join(where)}
ORDER BY M.TRANS_DT, M.TRANS_NO, M.TRANS_SEQ
"""
    return sql, params


def q_cust(a):
    """거래처 찾기 (수주처·메이커 코드 확인용)."""
    sql = """
SELECT CUST_CD AS 거래처코드, CUST_NM AS 거래처명, CUST_ENM AS 영문명,
       CUST_TYPE AS 구분, MAKER_CD AS 업체코드
FROM BBA010T (NOLOCK)
WHERE CUST_CD LIKE ? OR CUST_NM LIKE ? OR CUST_ENM LIKE ? OR MAKER_CD LIKE ?
ORDER BY CUST_CD
"""
    k = _like(a.keyword)
    return sql, [k, k, k, k]


def q_menu(a):
    """화면 ID ↔ 메뉴 이름 (ZBB010T)."""
    sql = """
SELECT PGM_ID AS 화면ID, PGM_NM AS 메뉴명, UP_PGM_ID AS 상위, LANG_CD AS 언어, USE_FLAG AS 사용
FROM ZBB010T (NOLOCK)
WHERE PGM_ID LIKE ? OR PGM_NM LIKE ?
ORDER BY UP_PGM_ID, MENU_SEQ
"""
    k = _like(a.keyword or "%")
    return sql, [k, k]


def q_tables(a):
    sql = """
SELECT TABLE_NAME AS 테이블, TABLE_TYPE AS 종류
FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_NAME LIKE ?
ORDER BY TABLE_NAME
"""
    return sql, [_like(a.keyword or "%")]


def q_cols(a):
    sql = """
SELECT COLUMN_NAME AS 컬럼, DATA_TYPE AS 형식, CHARACTER_MAXIMUM_LENGTH AS 길이, IS_NULLABLE AS NULL허용
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = ?
ORDER BY ORDINAL_POSITION
"""
    return sql, [a.table.upper()]


BUILDERS = {
    "po": q_po, "backlog": q_backlog, "open-po": q_open_po, "item": q_item,
    "receipts": q_receipts, "cust": q_cust, "menu": q_menu, "tables": q_tables, "cols": q_cols,
}


def build(cmd, args):
    return BUILDERS[cmd](args)


def add_parsers(sub, common, func):
    p = sub.add_parser("po", parents=[common], help="PO 번호로 수주·발주·입고 진행 (예: F5DTP261210-001, %%261210%%)")
    p.add_argument("po_no")
    p = sub.add_parser("backlog", parents=[common], help="수주 미납")
    p.add_argument("--cust", help="수주처 코드 또는 이름 (예: 1010)")
    p.add_argument("--maker", help="연결 발주처 이름 (예: 연호)")
    p.add_argument("--item", help="품목코드/품명 일부")
    p.add_argument("--due", help="이 날짜까지 납기 (YYYYMMDD 또는 MMDD)")
    p = sub.add_parser("open-po", parents=[common], help="메이커 발주 미입고")
    p.add_argument("--maker", help="발주처 코드 또는 이름 (예: KET, 연호)")
    p.add_argument("--item")
    p.add_argument("--due", help="이 날짜까지 납기")
    p = sub.add_parser("item", parents=[common], help="품목 찾기 + 재고")
    p.add_argument("keyword")
    p = sub.add_parser("receipts", parents=[common], help="기간별 입고(수불) 내역")
    p.add_argument("date_from", help="시작일 (YYYYMMDD 또는 MMDD)")
    p.add_argument("date_to", nargs="?", help="종료일 (생략 시 하루)")
    p.add_argument("--maker")
    p.add_argument("--item")
    p.add_argument("--kind", default="1", help="수불 구분 TRANS_KIND (기본 1=입고, 검증 필요)")
    p = sub.add_parser("cust", parents=[common], help="거래처 찾기")
    p.add_argument("keyword")
    p = sub.add_parser("menu", parents=[common], help="화면 ID ↔ 메뉴명")
    p.add_argument("keyword", nargs="?")
    p = sub.add_parser("tables", parents=[common], help="테이블 목록")
    p.add_argument("keyword", nargs="?")
    p = sub.add_parser("cols", parents=[common], help="테이블 컬럼 보기")
    p.add_argument("table")
    for name in BUILDERS:
        sub.choices[name].set_defaults(func=func)
