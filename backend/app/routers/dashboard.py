from __future__ import annotations
from fastapi import APIRouter
from app.db import db, rows_to_list
from app.services.common import (
    RELEASE_SELECT,
    advance_bucket,
    annotate_release,
)

router = APIRouter(tags=["总览"])


@router.get("/总览")
def overview():
    with db() as conn:
        counts = {}
        for name in ("待入闸", "已入闸", "晋升中", "已放行", "回滚中", "已回滚", "已关闭"):
            counts[name] = conn.execute(
                "SELECT COUNT(*) AS c FROM releases WHERE status=?", (name,)
            ).fetchone()["c"]
        # 冻结数：入闸后翻红被冻结、仍在途/已落地但不得再向更高环境推进的单
        frozen_count = conn.execute(
            "SELECT COUNT(*) AS c FROM releases WHERE frozen=1"
        ).fetchone()["c"]
        # 在途保留冻结单（不再因翻红从总览消失），冻结由行内冻结钉露出
        active = [
            annotate_release(r)
            for r in conn.execute(
                RELEASE_SELECT
                + " WHERE r.status IN ('已入闸','晋升中','已放行','回滚中') ORDER BY r.frozen DESC, r.id DESC"
            ).fetchall()
        ]
        gap_count = sum(1 for r in active if r["冻结钉"] == "缺口")
        versions = rows_to_list(
            conn.execute(
                """
                SELECT a.name AS 应用, e.code AS 环境, e.name AS 环境名,
                       v.version AS 版本, v.updated_at AS 更新时间
                FROM app_env_versions v
                JOIN apps a ON a.id = v.app_id
                JOIN environments e ON e.id = v.env_id
                ORDER BY a.id, e.sort_order
                """
            ).fetchall()
        )
        health = rows_to_list(
            conn.execute(
                """
                SELECT i.id AS 编号, a.name AS 应用, e.code AS 环境, i.version AS 版本,
                       i.health AS 健康, i.release_id AS 发版单编号, i.updated_at AS 更新时间
                FROM instances i
                JOIN apps a ON a.id = i.app_id
                JOIN environments e ON e.id = i.env_id
                ORDER BY a.id, e.sort_order, i.id
                """
            ).fetchall()
        )
        bucket = advance_bucket(conn)
        return {
            "分布": counts,
            "冻结数": frozen_count,
            "冻结钉缺口数": gap_count,
            "在途": active,
            "环境版本": versions,
            "实例": health,
            "推进桶": bucket,
            "无缺口": bucket["无缺口"],
        }
