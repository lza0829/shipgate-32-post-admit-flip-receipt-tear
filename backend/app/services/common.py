from __future__ import annotations
from datetime import datetime
from fastapi import HTTPException


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def audit(conn, kind: str, ref_id: int | None, action: str, note: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_events(kind, ref_id, action, created_at, note) VALUES (?, ?, ?, ?, ?)",
        (kind, ref_id, action, now_str(), note),
    )


def get_setting(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def next_serial(conn) -> str:
    day = datetime.now().strftime("%Y%m%d")
    prefix = f"发{day}"
    row = conn.execute(
        "SELECT serial FROM releases WHERE serial LIKE ? ORDER BY serial DESC LIMIT 1",
        (prefix + "%",),
    ).fetchone()
    n = 1
    if row and len(row["serial"]) >= 4:
        try:
            n = int(row["serial"][-4:]) + 1
        except ValueError:
            n = 1
    return f"{prefix}{n:04d}"


RELEASE_SELECT = """
SELECT r.id AS 编号,
       r.serial AS 发版单号,
       r.app_id AS 应用编号,
       a.name AS 应用,
       a.owner AS 负责人,
       a.status AS 应用状态,
       r.target_version AS 目标版本,
       r.artifact_digest AS 制品摘要,
       r.status AS 状态,
       r.pipeline_status AS 流水线,
       r.pipeline_snapshot_at_admit AS 入闸流水线快照,
       r.frozen AS 冻结,
       r.frozen_at AS 冻结时间,
       r.frozen_reason AS 冻结原因,
       r.red_after_admit_at AS 入闸后翻红时间,
       r.current_env_id AS 当前环境编号,
       e.code AS 当前环境,
       e.name AS 当前环境名,
       r.canary_ratio AS 金丝雀比例,
       r.note AS 备注,
       r.created_at AS 申请时间,
       r.admitted_at AS 入闸时间,
       r.released_at AS 放行时间,
       r.rolled_back_at AS 回滚时间
FROM releases r
JOIN apps a ON a.id = r.app_id
LEFT JOIN environments e ON e.id = r.current_env_id
"""


def get_release(conn, release_id: int):
    row = conn.execute(RELEASE_SELECT + " WHERE r.id=?", (release_id,)).fetchone()
    if not row:
        raise HTTPException(404, "发版单不存在")
    return row


def env_by_code(conn, code: str):
    row = conn.execute("SELECT * FROM environments WHERE code=?", (code,)).fetchone()
    if not row:
        raise HTTPException(400, f"环境不存在：{code}")
    return row


def env_by_id(conn, env_id: int):
    row = conn.execute("SELECT * FROM environments WHERE id=?", (env_id,)).fetchone()
    if not row:
        raise HTTPException(400, "环境不存在")
    return row


def ordered_envs(conn):
    return conn.execute("SELECT * FROM environments ORDER BY sort_order").fetchall()


def active_release_window(conn, env_id: int):
    return conn.execute(
        """
        SELECT * FROM release_windows
        WHERE env_id=? AND status='窗开'
        ORDER BY id DESC LIMIT 1
        """,
        (env_id,),
    ).fetchone()


def active_rollback_window(conn, env_id: int):
    return conn.execute(
        """
        SELECT * FROM rollback_windows
        WHERE env_id=? AND status='窗开'
        ORDER BY id DESC LIMIT 1
        """,
        (env_id,),
    ).fetchone()


def set_app_env_version(conn, app_id: int, env_id: int, version: str) -> None:
    conn.execute(
        """
        INSERT INTO app_env_versions(app_id, env_id, version, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(app_id, env_id) DO UPDATE SET version=excluded.version, updated_at=excluded.updated_at
        """,
        (app_id, env_id, version, now_str()),
    )


def upsert_instance(conn, app_id: int, env_id: int, version: str, health: str, release_id: int | None) -> None:
    row = conn.execute(
        "SELECT id FROM instances WHERE app_id=? AND env_id=? AND version=?",
        (app_id, env_id, version),
    ).fetchone()
    if row:
        conn.execute(
            "UPDATE instances SET health=?, release_id=?, updated_at=? WHERE id=?",
            (health, release_id, now_str(), row["id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO instances(app_id, env_id, version, health, release_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (app_id, env_id, version, health, release_id, now_str()),
        )


def assert_app_enabled(conn, app_id: int):
    row = conn.execute("SELECT * FROM apps WHERE id=?", (app_id,)).fetchone()
    if not row:
        raise HTTPException(404, "应用不存在")
    if row["status"] != "启用":
        raise HTTPException(400, "应用已停用，禁止入闸")
    return row

# ---------------------------------------------------------------------------
# 冻结钉读数：晋升页 / 翻红旁读 / 冻结钉旁读 / 快照旁读 / 推进桶 / 对账 / 审计
# 全部走同一套判定，保证「同一命运」，不允许各页各读一套。
# ---------------------------------------------------------------------------
# 拒因码与冻结钉同屏对读：冻结钉成立时必须有一个可核的拒因码。
REJECT_CODE_FROZEN = "FROZEN_AFTER_ADMIT"
REJECT_CODE_UNPINNED_RED = "PIN_GAP_UNPINNED_RED"
REJECT_CODE_ADMIT_SNAPSHOT_RED = "PIN_GAP_ADMIT_SNAPSHOT_RED"

REJECT_CODE_LABELS = {
    REJECT_CODE_FROZEN: "入闸后翻红已冻结",
    REJECT_CODE_UNPINNED_RED: "翻红已现但冻结钉未立",
    REJECT_CODE_ADMIT_SNAPSHOT_RED: "入闸快照为红，冻结钉未立",
}

# 入闸后仍算「在途」的状态——这些状态才谈得上「翻红后推进」。
INFLIGHT_STATUSES = ("已入闸", "晋升中", "已放行", "回滚中")


def _pin_fields(row) -> dict:
    """把「原始列名」与「RELEASE_SELECT 别名」统一成一套键，避免读侧各读一套。"""
    d = dict(row)
    alias = {
        "frozen": "冻结",
        "pipeline_status": "流水线",
        "status": "状态",
        "red_after_admit_at": "入闸后翻红时间",
        "frozen_at": "冻结时间",
        "pipeline_snapshot_at_admit": "入闸流水线快照",
    }
    out = {}
    for raw, al in alias.items():
        out[raw] = d.get(raw, d.get(al))
    out["id"] = d.get("id", d.get("编号"))
    return out


def freeze_pin(row) -> dict:
    """由 releases 行算出冻结钉读数（与写口判定同源，不做第二次解释）。

    以「冻结钉成立则晋升须拒」为准：钉成立即 blocked=真，
    不因当前灯色翻绿而松动（粘性）。
    以「冻结未立缺口」为准：翻红已现（灯色红 / 翻红时间 / 入闸快照红）
    而钉未立，即钉缺口，必须露出、且不得计入翻红后推进成功。
    """
    if row is None:
        return {
            "frozen": False, "pinned": False, "blocked": False,
            "pin_ok": None, "reason_code": "", "gap": "无发版单",
        }
    d = _pin_fields(row)
    frozen = bool(d.get("frozen") or 0)
    lamp_red = d.get("pipeline_status") == "红"
    status = d.get("status")
    inflight = status in INFLIGHT_STATUSES
    red_at = d.get("red_after_admit_at")
    frozen_at = d.get("frozen_at")
    snap = d.get("pipeline_snapshot_at_admit")
    snap_red = snap == "红"
    # 翻红已现：入闸后灯色红、翻红时间戳、或入闸快照本身就是红（override 入闸）
    red_seen = inflight and (lamp_red or bool(red_at) or snap_red)
    # 缺口：翻红已现而钉未立
    pin_gap = red_seen and not frozen
    # 钉成立须有据：钉时间 + 翻红时间 + 入闸快照，缺一即证据不全
    pin_evidence_ok = (not frozen) or (bool(frozen_at or red_at) and bool(snap))
    blocked = frozen or lamp_red or pin_gap
    if frozen:
        reason_code = REJECT_CODE_FROZEN
    elif pin_gap and not snap_red:
        reason_code = REJECT_CODE_UNPINNED_RED
    elif pin_gap and snap_red:
        reason_code = REJECT_CODE_ADMIT_SNAPSHOT_RED
    else:
        reason_code = ""
    if frozen:
        gap = "" if pin_evidence_ok else "冻结证据不全"
    elif pin_gap:
        gap = "入闸快照翻红" if snap_red else "翻红未立钉"
    else:
        gap = ""
    return {
        "frozen": frozen,
        "pinned": frozen,
        "blocked": blocked,
        "pin_ok": (not pin_gap) and pin_evidence_ok,
        "reason_code": reason_code,
        "gap": gap,
        "red_after_admit_at": red_at,
        "snapshot_at_admit": snap,
        "frozen_at": frozen_at,
    }


def annotate_release(row) -> dict:
    """在发版单行上附加冻结钉旁读字段（各读侧共用，保证同一命运）。"""
    d = dict(row)
    pin = freeze_pin(d)
    status = _pin_fields(d)["status"]
    d["冻结钉"] = "已立" if pin["frozen"] else ("缺口" if pin["gap"] else "未立")
    d["冻结钉落点"] = pin["gap"]
    d["拒因码"] = pin["reason_code"]
    d["冻结拦截"] = pin["blocked"]
    d["可晋升"] = bool(not pin["blocked"] and status in ("已入闸", "晋升中"))
    return d


def advance_bucket(conn) -> dict:
    """推进桶：翻红后推进成功的可核计数（对账 / 总览 / 审计共用一口径）。

    口径：
      - 放行晋升事件计入推进桶；
      - 冻结钉成立后、或翻红时间之后的放行事件 = 「翻红后放行」，属暗加，不得计入；
      - 钉缺口单（在途、翻红已现、钉未立）单独计数，未清则整体不算无缺口。
    """
    total = conn.execute(
        "SELECT COUNT(*) c FROM promote_events WHERE decision='放行'"
    ).fetchone()["c"]
    rejected = conn.execute(
        "SELECT COUNT(*) c FROM promote_events WHERE decision='拒绝'"
    ).fetchone()["c"]
    # 暗加：钉下放行 + 翻红后的放行。
    # 定序以「事件序」为准而非秒级时间戳：frozen_after_event_id 记录立钉瞬间的
    # 最大事件 id，晚于该水位才出现的放行才算「翻红后推进」。同秒内的先放后红
    # 不算暗加（否则会把合法历史误判成假推进）。
    # 未立钉的单（钉缺口）退回时间戳比对作为兜底。
    after_red = conn.execute(
        """
        SELECT COUNT(*) c FROM promote_events p
        JOIN releases r ON r.id=p.release_id
        WHERE p.decision='放行'
          AND (
               (r.frozen=1 AND p.id > r.frozen_after_event_id)
               OR (r.frozen=0 AND r.red_after_admit_at IS NOT NULL
                   AND p.created_at >= r.red_after_admit_at)
          )
        """
    ).fetchone()["c"]
    # 钉缺口单：在途、翻红已现（灯红/翻红时间/入闸快照红）、钉未立
    gap_rows = conn.execute(
        """
        SELECT COUNT(*) c FROM releases
        WHERE status IN ('已入闸','晋升中','已放行','回滚中')
          AND frozen=0
          AND (pipeline_status='红'
               OR red_after_admit_at IS NOT NULL
               OR pipeline_snapshot_at_admit='红')
        """
    ).fetchone()["c"]
    counted = total - after_red
    return {
        "放行晋升数": total,
        "拒绝数": rejected,
        "翻红后放行数": after_red,
        "暗加": after_red,
        "计入推进数": counted,
        "推进差额": total - counted,
        "钉缺口单数": gap_rows,
        "无缺口": after_red == 0 and gap_rows == 0,
    }



