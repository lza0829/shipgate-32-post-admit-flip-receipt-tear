from __future__ import annotations
from fastapi import APIRouter
from app.db import db, rows_to_list
from app.services.common import (
    REJECT_CODE_LABELS,
    RELEASE_SELECT,
    advance_bucket,
    annotate_release,
)

router = APIRouter(tags=["对账"])


@router.get("/对账")
def reconcile():
    with db() as conn:
        release_stats = {
            "申请数": conn.execute("SELECT COUNT(*) AS c FROM releases").fetchone()["c"],
            "已放行": conn.execute(
                "SELECT COUNT(*) AS c FROM releases WHERE status='已放行'"
            ).fetchone()["c"],
            "已回滚": conn.execute(
                "SELECT COUNT(*) AS c FROM releases WHERE status='已回滚'"
            ).fetchone()["c"],
            "在途": conn.execute(
                """
                SELECT COUNT(*) AS c FROM releases
                WHERE status IN ('已入闸','晋升中','已放行','回滚中')
                """
            ).fetchone()["c"],
        }
        version_vs_instance = rows_to_list(
            conn.execute(
                """
                SELECT a.name AS 应用, e.code AS 环境,
                       v.version AS 名册版本,
                       GROUP_CONCAT(i.version, ',') AS 实例版本们,
                       SUM(CASE WHEN i.health='探针红' THEN 1 ELSE 0 END) AS 红灯数
                FROM app_env_versions v
                JOIN apps a ON a.id = v.app_id
                JOIN environments e ON e.id = v.env_id
                LEFT JOIN instances i ON i.app_id = v.app_id AND i.env_id = v.env_id
                GROUP BY v.app_id, v.env_id
                ORDER BY a.id, e.sort_order
                """
            ).fetchall()
        )
        promote_count = conn.execute("SELECT COUNT(*) AS c FROM promote_events").fetchone()["c"]
        rejected_count = conn.execute(
            "SELECT COUNT(*) AS c FROM promote_events WHERE decision='拒绝'"
        ).fetchone()["c"]
        bucket = advance_bucket(conn)

        # 冻结清单：钉成立的在途/已落地单，附冻结钉旁读与拒因码，供“冻结钉∪拒因码”同屏对读
        frozen_list = []
        for row in conn.execute(
            RELEASE_SELECT + " WHERE r.frozen=1 ORDER BY r.red_after_admit_at, r.id"
        ).fetchall():
            a = annotate_release(row)
            frozen_list.append(
                {
                    "编号": a["编号"],
                    "发版单号": a["发版单号"],
                    "应用": a["应用"],
                    "状态": a["状态"],
                    "流水线": a["流水线"],
                    "入闸流水线快照": a["入闸流水线快照"],
                    "入闸后翻红时间": a["入闸后翻红时间"],
                    "冻结时间": a["冻结时间"],
                    "冻结原因": a["冻结原因"],
                    "冻结钉": a["冻结钉"],
                    "拒因码": a["拒因码"],
                }
            )

        # 钉缺口清单：翻红已现而钉未立，缺口未清即算翻红后推进风险
        gap_list = []
        for row in conn.execute(
            RELEASE_SELECT
            + " WHERE r.status IN ('已入闸','晋升中','已放行','回滚中') AND r.frozen=0"
            " AND (r.pipeline_status='红' OR r.red_after_admit_at IS NOT NULL"
            " OR r.pipeline_snapshot_at_admit='红')"
        ).fetchall():
            a = annotate_release(row)
            gap_list.append(
                {
                    "编号": a["编号"],
                    "发版单号": a["发版单号"],
                    "应用": a["应用"],
                    "状态": a["状态"],
                    "流水线": a["流水线"],
                    "入闸流水线快照": a["入闸流水线快照"],
                    "冻结钉": a["冻结钉"],
                    "冻结钉落点": a["冻结钉落点"],
                    "拒因码": a["拒因码"],
                }
            )

        rejection_list = rows_to_list(
            conn.execute(
                """
                SELECT p.id AS 编号, r.serial AS 发版单号, e.code AS 目标环境,
                       p.created_at AS 时间, p.note AS 拒因,
                       p.reason_code AS 拒因码
                FROM promote_events p
                JOIN releases r ON r.id = p.release_id
                LEFT JOIN environments e ON e.id = p.to_env_id
                WHERE p.decision='拒绝'
                ORDER BY p.id DESC
                """
            ).fetchall()
        )
        for r in rejection_list:
            r["拒因码释义"] = REJECT_CODE_LABELS.get(r["拒因码"], "")

        return {
            "发版统计": release_stats,
            "晋升事件数": promote_count,
            "晋升拒绝数": rejected_count,
            "冻结数": len(frozen_list),
            "冻结清单": frozen_list,
            "冻结钉缺口清单": gap_list,
            "冻结钉缺口数": len(gap_list),
            "晋升拒绝清单": rejection_list,
            "推进桶": bucket,
            "推进差额": bucket["推进差额"],
            # 翻红后推进成功必须可核；缺口未清时推进桶「不计」该成功（给 None），
            # 但原始计数仍随「推进桶」露出，审计可重放，不做掩埋。
            "翻红后推进成功数": bucket["翻红后放行数"],
            "推进桶计入翻红后推进": bucket["翻红后放行数"] if bucket["无缺口"] else None,
            "无缺口": bucket["无缺口"],
            "名册与实例": version_vs_instance,
        }
