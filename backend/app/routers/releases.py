from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import POST_ADMIT_STATUSES, db, db_immediate, row_to_dict
from app.services.common import (
    RELEASE_SELECT,
    REJECT_CODE_LABELS,
    annotate_release,
    assert_app_enabled,
    audit,
    freeze_pin,
    get_release,
    get_setting,
    next_serial,
    now_str,
)

router = APIRouter(tags=["发版单"])


class ReleaseIn(BaseModel):
    应用编号: int
    目标版本: str = Field(min_length=1)
    制品摘要: str = ""
    金丝雀比例: int | None = None
    备注: str = ""


class PipelineIn(BaseModel):
    流水线: str


def _pin(conn, release_id: int, now: str, reason: str) -> None:
    """立冻结钉：钉 + 钉时间 + 首次翻红时间 + 事件水位 + 原因一并写，保证钉有据可核。"""
    watermark = conn.execute(
        "SELECT COALESCE(MAX(id),0) m FROM promote_events WHERE release_id=?", (release_id,)
    ).fetchone()["m"]
    conn.execute(
        """
        UPDATE releases
        SET pipeline_status='红', frozen=1,
            frozen_at=COALESCE(frozen_at, ?),
            red_after_admit_at=COALESCE(red_after_admit_at, ?),
            frozen_after_event_id=CASE WHEN frozen_after_event_id=0 THEN ? ELSE frozen_after_event_id END,
            frozen_reason=CASE WHEN frozen_reason='' THEN ? ELSE frozen_reason END
        WHERE id=?
        """,
        (now, now, watermark, reason, release_id),
    )


def heal_missing_pin(conn, release_id: int, now: str) -> bool:
    """钉缺口收口：翻红已现而钉未立（旧库脏行/半截写）时补钉。

    写口在进行任何判定前先收口缺口，避免「缺口未清」状态下继续推进；
    补钉与拒绝留痕同事务，缺口不会既不清也不拒。
    """
    r = conn.execute("SELECT * FROM releases WHERE id=?", (release_id,)).fetchone()
    if r is None:
        return False
    pin = freeze_pin(r)
    if pin["gap"] and not pin["frozen"]:
        _pin(conn, release_id, now, f"缺口收口：{pin['gap']}")
        audit(conn, "发版单", release_id, "钉缺口收口", f"{pin['gap']}｜{pin['reason_code']}")
        return True
    return False


def _detail(conn, release_id: int) -> dict:
    """发版详情：行旁读 + 晋升事件 + 冻结钉读数，三处同一口径。"""
    row = get_release(conn, release_id)
    out = annotate_release(row)
    events = [
        dict(e)
        for e in conn.execute(
            """
            SELECT p.id AS 编号, p.decision AS 裁决, p.created_at AS 时间,
                   p.reason_code AS 拒因码, p.note AS 备注,
                   f.code AS 从环境, t.code AS 到环境
            FROM promote_events p
            LEFT JOIN environments f ON f.id=p.from_env_id
            LEFT JOIN environments t ON t.id=p.to_env_id
            WHERE p.release_id=? ORDER BY p.id
            """,
            (release_id,),
        ).fetchall()
    ]
    pin = freeze_pin(row)
    out["冻结钉旁读"] = pin
    # 冻结钉 ∪ 拒因码同屏对读：钉成立/缺口都必须有一个可核拒因码与释义
    out["拒因码释义"] = REJECT_CODE_LABELS.get(pin["reason_code"], "")
    out["晋升事件"] = events
    # 推进差额：冻结拦截下仍出现在事件里的放行条数，必须与「推进成功」互斥
    out["推进差额"] = sum(1 for e in events if e["裁决"] == "放行" and pin["blocked"])
    out["推进成功"] = (not pin["blocked"]) and any(e["裁决"] == "放行" for e in events)
    return out


@router.get("/发版单")
def list_releases():
    with db() as conn:
        rows = conn.execute(RELEASE_SELECT + " ORDER BY r.id DESC").fetchall()
        return [annotate_release(r) for r in rows]


@router.get("/发版单/{release_id}")
def one_release(release_id: int):
    with db() as conn:
        return _detail(conn, release_id)


@router.post("/发版单")
def create_release(body: ReleaseIn):
    with db() as conn:
        assert_app_enabled(conn, body.应用编号)
        ratio = body.金丝雀比例
        if ratio is None:
            ratio = int(get_setting(conn, "金丝雀默认比例", "10") or "10")
        if ratio < 0 or ratio > 100:
            raise HTTPException(400, "金丝雀比例须在 0 到 100")
        serial = next_serial(conn)
        now = now_str()
        cur = conn.execute(
            """
            INSERT INTO releases(
              serial, app_id, target_version, artifact_digest, status, pipeline_status,
              canary_ratio, note, created_at
            ) VALUES (?, ?, ?, ?, '待入闸', '未回执', ?, ?, ?)
            """,
            (serial, body.应用编号, body.目标版本, body.制品摘要, ratio, body.备注, now),
        )
        rid = cur.lastrowid
        audit(conn, "发版单", rid, "申请发版", serial)
        return annotate_release(get_release(conn, rid))


@router.post("/发版单/{release_id}/入闸")
def admit(release_id: int):
    # 入闸与流水线翻红都可能并发，取写锁串行化，避免「入闸瞬间翻红」丢钉。
    with db_immediate() as conn:
        r = conn.execute("SELECT * FROM releases WHERE id=?", (release_id,)).fetchone()
        if not r:
            raise HTTPException(404, "发版单不存在")
        if r["status"] != "待入闸":
            raise HTTPException(400, "仅待入闸可入闸")
        assert_app_enabled(conn, r["app_id"])
        must_green = get_setting(conn, "入闸须流水线绿", "是") == "是"
        if must_green and r["pipeline_status"] != "绿":
            raise HTTPException(400, "流水线未绿，禁止入闸")
        if not r["artifact_digest"]:
            raise HTTPException(400, "缺少制品摘要，禁止入闸")
        active = conn.execute(
            """
            SELECT id FROM releases
            WHERE app_id=? AND id!=? AND status IN ('已入闸','晋升中','已放行','回滚中')
            """,
            (r["app_id"], release_id),
        ).fetchone()
        if active:
            raise HTTPException(400, "同应用已有在途发版单，禁止并行入闸")
        test = conn.execute("SELECT id FROM environments WHERE code='测'").fetchone()
        now = now_str()
        # 入闸快照：以入闸当时的流水线结论作数
        conn.execute(
            """
            UPDATE releases
            SET status='已入闸', admitted_at=?, current_env_id=?,
                pipeline_snapshot_at_admit=?, frozen=0, frozen_at=NULL,
                red_after_admit_at=NULL, frozen_reason=''
            WHERE id=?
            """,
            (now, test["id"], r["pipeline_status"], release_id),
        )
        # 快照落红（「入闸须流水线绿=否」的旁路）：翻红已现而钉未立即成缺口，
        # 入闸即立钉，避免留下「红快照 + 无钉」的假推进入口。
        if r["pipeline_status"] == "红":
            _pin(conn, release_id, now, "入闸快照为红")
            audit(conn, "发版单", release_id, "入闸即冻结", "入闸快照为红，冻结钉已立")
        audit(
            conn, "发版单", release_id, "入闸",
            f"{r['serial']} 入闸快照流水线={r['pipeline_status']}",
        )
        return annotate_release(get_release(conn, release_id))


@router.post("/发版单/{release_id}/流水线")
def set_pipeline(release_id: int, body: PipelineIn):
    if body.流水线 not in ("未回执", "绿", "红"):
        raise HTTPException(400, "流水线状态非法")
    # 写口取写锁：与晋升写口互斥，并发翻红/晋升只有一个结局
    with db_immediate() as conn:
        r = conn.execute("SELECT * FROM releases WHERE id=?", (release_id,)).fetchone()
        if not r:
            raise HTTPException(404, "发版单不存在")
        now = now_str()
        if r["status"] not in POST_ADMIT_STATUSES:
            # 入闸前的红绿只影响入闸当下红绿闸（另立），不产生冻结
            conn.execute(
                "UPDATE releases SET pipeline_status=? WHERE id=?",
                (body.流水线, release_id),
            )
            audit(conn, "发版单", release_id, "流水线回执", body.流水线)
            return annotate_release(get_release(conn, release_id))

        # —— 入闸后：翻红即冻结（臂一，fail-closed）——
        if body.流水线 == "红":
            already_frozen = bool(r["frozen"])
            _pin(conn, release_id, now, "入闸后翻红")
            if already_frozen:
                audit(conn, "发版单", release_id, "入闸后翻红", f"重复翻红维持冻结@{now}")
            else:
                audit(
                    conn, "发版单", release_id, "入闸后翻红",
                    f"事后翻红冻结@{now}，入闸快照={r['pipeline_snapshot_at_admit']}",
                )
        else:
            # 翻绿/未回执只改流水线灯色；冻结钉粘性，不因翻绿而解除
            conn.execute(
                "UPDATE releases SET pipeline_status=? WHERE id=?",
                (body.流水线, release_id),
            )
            if r["frozen"]:
                audit(
                    conn, "发版单", release_id, "流水线回执",
                    f"{body.流水线}（冻结维持，不得向更高环境推进）",
                )
            else:
                audit(conn, "发版单", release_id, "流水线回执", body.流水线)
        return annotate_release(get_release(conn, release_id))
