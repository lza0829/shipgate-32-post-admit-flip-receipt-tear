from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  owner TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '启用' CHECK(status IN ('启用','停用'))
);
CREATE TABLE IF NOT EXISTS environments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  sort_order INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS app_env_versions (
  app_id INTEGER NOT NULL,
  env_id INTEGER NOT NULL,
  version TEXT NOT NULL DEFAULT '',
  updated_at TEXT,
  PRIMARY KEY(app_id, env_id),
  FOREIGN KEY(app_id) REFERENCES apps(id),
  FOREIGN KEY(env_id) REFERENCES environments(id)
);
CREATE TABLE IF NOT EXISTS releases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  serial TEXT NOT NULL UNIQUE,
  app_id INTEGER NOT NULL,
  target_version TEXT NOT NULL,
  artifact_digest TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '待入闸'
    CHECK(status IN ('待入闸','已入闸','晋升中','已放行','回滚中','已回滚','已关闭')),
  pipeline_status TEXT NOT NULL DEFAULT '未回执'
    CHECK(pipeline_status IN ('未回执','绿','红')),
  pipeline_snapshot_at_admit TEXT,
  frozen INTEGER NOT NULL DEFAULT 0 CHECK(frozen IN (0, 1)),
  red_after_admit_at TEXT,
  frozen_at TEXT,
  frozen_reason TEXT NOT NULL DEFAULT '',
  frozen_after_event_id INTEGER NOT NULL DEFAULT 0,
  current_env_id INTEGER,
  canary_ratio INTEGER NOT NULL DEFAULT 10,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  admitted_at TEXT,
  released_at TEXT,
  rolled_back_at TEXT,
  FOREIGN KEY(app_id) REFERENCES apps(id),
  FOREIGN KEY(current_env_id) REFERENCES environments(id)
);
CREATE TABLE IF NOT EXISTS promote_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  release_id INTEGER NOT NULL,
  from_env_id INTEGER,
  to_env_id INTEGER NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('放行','拒绝')),
  created_at TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  reason_code TEXT NOT NULL DEFAULT '',
  FOREIGN KEY(release_id) REFERENCES releases(id),
  FOREIGN KEY(from_env_id) REFERENCES environments(id),
  FOREIGN KEY(to_env_id) REFERENCES environments(id)
);
CREATE TABLE IF NOT EXISTS release_windows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  env_id INTEGER NOT NULL,
  open_at TEXT NOT NULL,
  close_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '窗开' CHECK(status IN ('窗开','窗关')),
  FOREIGN KEY(env_id) REFERENCES environments(id)
);
CREATE TABLE IF NOT EXISTS rollback_windows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  env_id INTEGER NOT NULL,
  open_at TEXT NOT NULL,
  close_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '窗开' CHECK(status IN ('窗开','窗关')),
  FOREIGN KEY(env_id) REFERENCES environments(id)
);
CREATE TABLE IF NOT EXISTS instances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER NOT NULL,
  env_id INTEGER NOT NULL,
  version TEXT NOT NULL,
  health TEXT NOT NULL DEFAULT '探针绿' CHECK(health IN ('探针绿','探针红')),
  release_id INTEGER,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(app_id) REFERENCES apps(id),
  FOREIGN KEY(env_id) REFERENCES environments(id),
  FOREIGN KEY(release_id) REFERENCES releases(id)
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  ref_id INTEGER,
  action TEXT NOT NULL,
  created_at TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
"""

RELEASE_STATUSES = ("待入闸", "已入闸", "晋升中", "已放行", "回滚中", "已回滚", "已关闭")
PIPELINE_STATUSES = ("未回执", "绿", "红")
HEALTH_STATUSES = ("探针绿", "探针红")
WINDOW_STATUSES = ("窗开", "窗关")

# 入闸后在途/已落地状态：这些状态下翻红一律冻结
POST_ADMIT_STATUSES = ("已入闸", "晋升中", "已放行", "回滚中")

# 旧库增量迁移列（新库已由 SCHEMA 建好，这里幂等补列）
MIGRATION_COLUMNS = {
    "releases": {
        "pipeline_snapshot_at_admit": "TEXT",
        "frozen": "INTEGER NOT NULL DEFAULT 0",
        "red_after_admit_at": "TEXT",
        "frozen_at": "TEXT",
        "frozen_reason": "TEXT NOT NULL DEFAULT ''",
        "frozen_after_event_id": "INTEGER NOT NULL DEFAULT 0",
    },
    "promote_events": {
        "reason_code": "TEXT NOT NULL DEFAULT ''",
    },
}

# 冻结钉/拒因码/推进桶同命运的库级兜底：
# 写口之外（半截写、旧库脏行、手工 SQL）也不能让冻结钉与放行晋升同时成立。
# 触发器必须在增量迁移补列之后创建。
TRIGGERS = """
-- 入闸后灯色翻红即自动立钉：不允许出现「灯红无钉」的半截状态。
CREATE TRIGGER IF NOT EXISTS trg_pipeline_red_pins
AFTER UPDATE OF pipeline_status ON releases
WHEN NEW.pipeline_status='红'
 AND NEW.frozen=0
 AND NEW.status IN ('已入闸','晋升中','已放行','回滚中')
BEGIN
  UPDATE releases
     SET frozen=1,
         frozen_at=COALESCE(frozen_at, datetime('now','localtime')),
         red_after_admit_at=COALESCE(red_after_admit_at, datetime('now','localtime')),
         frozen_after_event_id=CASE WHEN frozen_after_event_id=0
             THEN (SELECT COALESCE(MAX(id),0) FROM promote_events WHERE release_id=NEW.id)
             ELSE frozen_after_event_id END,
         frozen_reason=CASE WHEN frozen_reason='' THEN '入闸后翻红' ELSE frozen_reason END
   WHERE id=NEW.id;
END;

-- 冻结钉粘性：钉一旦成立，任何写口都不得把 frozen 改回 0。
CREATE TRIGGER IF NOT EXISTS trg_freeze_sticky
BEFORE UPDATE OF frozen ON releases
WHEN OLD.frozen=1 AND NEW.frozen=0
BEGIN
  SELECT RAISE(ABORT, '冻结钉粘性：不得解除冻结');
END;

-- 冻结钉成立（或灯色已红）时，禁止再插入“放行”晋升事件：
-- 确保「冻结钉成立则晋升须拒」在库级成立，半截写口无法暗加推进桶。
CREATE TRIGGER IF NOT EXISTS trg_no_promote_after_freeze
BEFORE INSERT ON promote_events
WHEN NEW.decision='放行'
 AND EXISTS (
   SELECT 1 FROM releases r
    WHERE r.id=NEW.release_id
      AND (r.frozen=1 OR r.pipeline_status='红')
 )
BEGIN
  SELECT RAISE(ABORT, '冻结/翻红后禁止放行晋升');
END;
"""


# WAL 是库级持久设置，无需每个连接都切换（切换本身会触发 checkpoint/fsync）。
# 每个进程对每个库路径只初始化一次 WAL，普通短连接只做廉价 PRAGMA。
_WAL_INITIALIZED: set[str] = set()
_WAL_LOCK = __import__("threading").Lock()


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    key = str(DB_PATH)
    if key not in _WAL_INITIALIZED:
        with _WAL_LOCK:
            if key not in _WAL_INITIALIZED:
                # WAL：单写多读，配合 BEGIN IMMEDIATE 串行化写口；NORMAL 在 WAL 下仍保证提交落盘，
                # 同时避开本环境（WSL2 挂载盘）极高的 fsync 开销
                conn.execute("PRAGMA journal_mode=WAL")
                _WAL_INITIALIZED.add(key)
    # 并发写竞争时等待而非立刻 OperationalError，配合 BEGIN IMMEDIATE 串行化翻红/晋升
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def db_immediate():
    """写口专用：开启即取写锁，把并发的翻红与晋升串行化，杜绝双结局。"""
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        for table, columns in MIGRATION_COLUMNS.items():
            existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, decl in columns.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        # 触发器依赖迁移补出的列，必须在补列之后建
        conn.executescript(TRIGGERS)
        # 老库已冻结但缺事件水位的行：按翻红时间回填水位，
        # 否则历史合法放行会被误判成「翻红后暗加」。
        conn.execute(
            """
            UPDATE releases
               SET frozen_after_event_id=(
                   SELECT COALESCE(MAX(p.id), 0) FROM promote_events p
                    WHERE p.release_id=releases.id
                      AND (releases.red_after_admit_at IS NULL
                           OR p.created_at < releases.red_after_admit_at)
               )
             WHERE frozen=1 AND frozen_after_event_id=0
            """
        )


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def rows_to_list(rows) -> list[dict]:
    return [dict(r) for r in rows]
