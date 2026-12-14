"""DaeaH ERP 읽기 전용 조회 도구.

사용법은 같은 폴더의 README.md 참고.
- 서버/DB 이름은 C:\\DaeaH\\wowERP.ini [SERVER] 에서 읽습니다.
- 계정/비밀번호는 Windows 자격 증명 관리자(대상 이름 DaeaH_ERP_RO)에서 읽습니다.
  이 도구는 비밀번호를 화면이나 파일에 출력하지 않습니다.
- SELECT / WITH 로 시작하는 조회문만 실행하고, 매번 ROLLBACK 합니다.
"""
from __future__ import annotations

import argparse
import configparser
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import os
import re
import sys
from pathlib import Path

import queries

INI_PATH = Path(r"C:\DaeaH\wowERP.ini")
CRED_TARGET = "DaeaH_ERP_RO"
DEFAULT_MAX_ROWS = 2000
QUERY_TIMEOUT_SEC = 60
DRIVER_PREFERENCE = [
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Server Native Client 10.0",
    "SQL Server",
]


# ---------------------------------------------------------------- 설정 / 자격 증명
def read_server() -> tuple[str, str]:
    env_srv, env_db = os.environ.get("DAEAH_DB_SERVER"), os.environ.get("DAEAH_DB_NAME")
    if env_srv and env_db:
        return env_srv, env_db
    cp = configparser.ConfigParser()
    raw = INI_PATH.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            cp.read_string(raw.decode(enc))
            break
        except UnicodeDecodeError:
            continue
    return cp["SERVER"]["SERVER"], cp["SERVER"]["DATABASE"]


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR), ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
        ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR),
    ]


def read_credential(target: str = CRED_TARGET) -> tuple[str, str]:
    """Windows 자격 증명 관리자의 일반 자격 증명을 읽는다 (cmdkey /generic 으로 저장한 것)."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    pcred = ctypes.POINTER(_CREDENTIAL)()
    CRED_TYPE_GENERIC = 1
    if not advapi.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        raise SystemExit(
            f"[오류] Windows 자격 증명 '{target}' 이 없습니다.\n"
            f"  PowerShell 에서 직접 저장하세요 (비밀번호는 입력 창에 직접 입력):\n"
            f"  cmdkey /generic:{target} /user:<조회전용계정> /pass"
        )
    try:
        c = pcred.contents
        user = c.UserName
        blob = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
        pwd = blob.decode("utf-16le")
        return user, pwd
    finally:
        advapi.CredFree(pcred)


def pick_driver() -> str:
    import pyodbc
    installed = set(pyodbc.drivers())
    for d in DRIVER_PREFERENCE:
        if d in installed:
            return d
    raise SystemExit("[오류] SQL Server ODBC 드라이버가 없습니다.")


def connect():
    import pyodbc
    server, database = read_server()
    user, pwd = read_credential()
    driver = pick_driver()
    parts = [f"DRIVER={{{driver}}}", f"SERVER={server}", f"DATABASE={database}",
             f"UID={user}", f"PWD={pwd}", "APP=DaeaH-ERP-ReadOnly"]
    if driver.startswith("ODBC Driver 18"):
        parts.append("TrustServerCertificate=yes")
    try:
        conn = pyodbc.connect(";".join(parts), autocommit=False, timeout=15)
    except pyodbc.Error as e:
        # 오류 메시지에 비밀번호가 섞이지 않도록 연결 문자열은 출력하지 않는다
        raise SystemExit(f"[연결 실패] {server}/{database} ({driver}): {e.args[-1] if e.args else e}")
    conn.timeout = QUERY_TIMEOUT_SEC
    cur = conn.cursor()
    # ERP 사용자 작업을 막지 않도록 잠금 없이 읽기 (화면들도 NOLOCK 사용)
    cur.execute("SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    cur.close()
    return conn


# ---------------------------------------------------------------- 읽기 전용 보호
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|DENY|EXEC|EXECUTE|"
    r"INTO|BACKUP|RESTORE|DBCC|SHUTDOWN|KILL|OPENROWSET|OPENQUERY|OPENDATASOURCE|BULK|"
    r"SP_\w+|XP_\w+|WAITFOR|USE|SET)\b",
    re.I,
)


def strip_sql(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)  # 문자열 리터럴 안 단어는 검사하지 않음


def assert_read_only(sql: str) -> None:
    body = strip_sql(sql).strip().rstrip(";").strip()
    if ";" in body:
        raise SystemExit("[거부] 한 번에 한 문장만 실행할 수 있습니다.")
    if not re.match(r"^(SELECT|WITH)\b", body, re.I):
        raise SystemExit("[거부] SELECT / WITH 로 시작하는 조회문만 실행합니다.")
    m = _FORBIDDEN.search(body)
    if m:
        raise SystemExit(f"[거부] 조회 전용 도구라 '{m.group(0)}' 는 사용할 수 없습니다.")


# ---------------------------------------------------------------- 실행 / 출력
def run(sql: str, params: list | tuple = (), max_rows: int = DEFAULT_MAX_ROWS):
    assert_read_only(sql)
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        return cols, [list(r) for r in rows[:max_rows]], truncated
    finally:
        conn.rollback()
        conn.close()


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    if hasattr(v, "is_integer"):  # Decimal
        try:
            f = float(v)
            return f"{f:,.4f}".rstrip("0").rstrip(".")
        except Exception:
            pass
    return str(v).strip()


def _width(s: str) -> int:
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in s)


def print_table(cols, rows, truncated, limit_cols=40):
    if not cols:
        print("(결과 없음)")
        return
    data = [[_fmt(v)[:limit_cols] for v in r] for r in rows]
    w = [max([_width(c)] + [_width(r[i]) for r in data]) for i, c in enumerate(cols)]
    pad = lambda s, n: s + " " * (n - _width(s))
    print(" | ".join(pad(c, w[i]) for i, c in enumerate(cols)))
    print("-+-".join("-" * x for x in w))
    for r in data:
        print(" | ".join(pad(v, w[i]) for i, v in enumerate(r)))
    print(f"\n{len(rows)}행" + (" (최대 행 수에서 잘림, --max 로 조정)" if truncated else ""))


def save(cols, rows, path: str):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".csv":
        import csv
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            wr = csv.writer(f)
            wr.writerow(cols)
            wr.writerows([[_fmt(v) for v in r] for r in rows])
    else:
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(cols)
        for r in rows:
            ws.append([v.strip() if isinstance(v, str) else (float(v) if hasattr(v, "is_integer") and not isinstance(v, (int, float)) else v) for v in r])
        ws.freeze_panes = "A2"
        wb.save(p)
    print(f"저장: {p}")


# ---------------------------------------------------------------- CLI
def cmd_check(_args):
    server, database = read_server()
    print(f"서버: {server}  DB: {database}  드라이버: {pick_driver()}")
    user, _ = read_credential()
    print(f"자격 증명: {CRED_TARGET} (계정 {user}) 확인")
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT @@VERSION, SUSER_SNAME(), DB_NAME()")
        ver, login, db = cur.fetchone()
        print(f"연결 성공: 로그인={login}, DB={db}")
        print("SQL Server:", ver.splitlines()[0])
        cur.execute(
            "SELECT HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','INSERT'),"
            " HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','UPDATE'),"
            " HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','DELETE'),"
            " IS_MEMBER('db_datareader'), IS_SRVROLEMEMBER('sysadmin')"
        )
        ins, upd, dele, reader, sysadm = cur.fetchone()
        print(f"권한: 읽기(db_datareader)={bool(reader)}  쓰기(INSERT/UPDATE/DELETE)={bool(ins or upd or dele)}  sysadmin={bool(sysadm)}")
        if ins or upd or dele or sysadm:
            print("[경고] 이 계정은 쓰기 권한이 있습니다. 조회 전용 계정(db_datareader만)으로 바꾸는 것을 권장합니다.")
    finally:
        conn.rollback()
        conn.close()


def cmd_sql(args):
    sql = args.query
    if sql == "-":
        sql = sys.stdin.read()
    elif Path(sql).suffix.lower() == ".sql" and Path(sql).exists():
        sql = Path(sql).read_text(encoding="utf-8")
    output(args, sql, [])


def cmd_preset(args):
    sql, params = queries.build(args.cmd, args)
    output(args, sql, params)


def output(args, sql, params):
    if args.show_sql:
        assert_read_only(sql)
        print(sql.strip())
        if params:
            print("-- params:", params)
        return
    cols, rows, truncated = run(sql, params, args.max)
    if args.out:
        save(cols, rows, args.out)
    print_table(cols, rows, truncated)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="erp", description="DaeaH ERP 읽기 전용 조회")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", help="결과 저장 파일 (.xlsx 또는 .csv)")
    common.add_argument("--max", type=int, default=DEFAULT_MAX_ROWS, help="최대 행 수")
    common.add_argument("--show-sql", action="store_true", help="실행하지 않고 SQL만 출력")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="연결·권한 확인").set_defaults(func=cmd_check)
    p = sub.add_parser("sql", parents=[common], help="직접 조회 (SELECT만)")
    p.add_argument("query", help="SQL 문, .sql 파일 경로, 또는 - (표준입력)")
    p.set_defaults(func=cmd_sql)
    queries.add_parsers(sub, common, cmd_preset)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
