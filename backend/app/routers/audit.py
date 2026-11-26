from __future__ import annotations
from fastapi import APIRouter
from app.db import db, rows_to_list
from app.services.common import REJECT_CODE_LABELS, advance_bucket

router = APIRouter(tags=["审计"])


@router.get("/审计")
def list_audit():
    with db() as conn:
        rows = rows_to_list(
            conn.execute(
                """
                SELECT id AS 编号, kind AS 类别, ref_id AS 关联编号,
                       action AS 动作, created_at AS 时间, note AS 备注
                FROM audit_events ORDER BY id DESC LIMIT 200
                """
            ).fetchall()
        )
        for row in rows:
            # 晋升拒绝在备注头带拒因码：拆出来同屏对读，便于重放对齐
            if row["动作"] == "晋升拒绝" and row["备注"]:
                head = row["备注"].split("｜", 1)[0]
                if head in REJECT_CODE_LABELS:
                    row["拒因码"] = head
                    row["拒因码释义"] = REJECT_CODE_LABELS[head]
        return rows


@router.get("/审计/旁读")
def audit_sidecar():
    """审计时序旁读：推进桶 + 拒因码表 + 翻红后假推进回执揭穿。

    与对账/总览共用 advance_bucket 一口径，不做第二套解释：
    翻红后放行数 > 0 即有暗加，重放可直接据此揭穿「翻红后推进成功」的假回执。
    """
    with db() as conn:
        bucket = advance_bucket(conn)
        forged = rows_to_list(
            conn.execute(
                """
                SELECT p.id AS 事件编号, r.serial AS 发版单号, r.frozen AS 冻结,
                       r.red_after_admit_at AS 入闸后翻红时间, p.created_at AS 放行时间,
                       p.note AS 备注
                FROM promote_events p
                JOIN releases r ON r.id=p.release_id
                WHERE p.decision='放行'
                  AND (
                       (r.frozen=1 AND p.id > r.frozen_after_event_id)
                       OR (r.frozen=0 AND r.red_after_admit_at IS NOT NULL
                           AND p.created_at >= r.red_after_admit_at)
                  )
                ORDER BY p.id
                """
            ).fetchall()
        )
        rejections = rows_to_list(
            conn.execute(
                """
                SELECT r.serial AS 发版单号, p.reason_code AS 拒因码, p.created_at AS 时间,
                       p.note AS 拒因
                FROM promote_events p JOIN releases r ON r.id=p.release_id
                WHERE p.decision='拒绝' ORDER BY p.id DESC LIMIT 100
                """
            ).fetchall()
        )
        return {
            "推进桶": bucket,
            "无缺口": bucket["无缺口"],
            "翻红后放行事件": forged,
            "拒因码释义": REJECT_CODE_LABELS,
            "晋升拒绝": rejections,
        }
