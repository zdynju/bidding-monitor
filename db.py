"""
招投标监控系统 - SQLite 存储与去重
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from config import DATABASE_PATH


class BiddingDB:
    """招投标公告数据库"""

    def __init__(self, db_path=DATABASE_PATH):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self.stats = {"new": 0, "duplicate": 0, "error": 0}
        self._init_tables()

    def _get_conn(self):
        return sqlite3.connect(self.db_path)

    def _init_tables(self):
        """初始化数据库表"""
        with self._get_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS notices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT,
                    date_raw TEXT,
                    date_parsed TEXT,
                    source_platform TEXT,
                    type_tag TEXT,
                    content TEXT,
                    keyword_score TEXT,
                    keyword_matches TEXT,
                    matched INTEGER DEFAULT 0,
                    fields_json TEXT,
                    is_read INTEGER DEFAULT 0,
                    is_pushed INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_fingerprint ON notices(fingerprint)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_created ON notices(created_at)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_platform ON notices(source_platform)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_matched ON notices(matched)
            """)
            conn.commit()

    def insert(self, notice):
        """插入公告，指纹已存在时跳过，返回是否为新记录"""
        fingerprint = notice.get("fingerprint", "")
        if not fingerprint:
            self.stats["error"] += 1
            return False

        try:
            with self._get_conn() as conn:
                # 检查是否存在
                existing = conn.execute(
                    "SELECT id FROM notices WHERE fingerprint = ?", (fingerprint,)
                ).fetchone()

                if existing:
                    self.stats["duplicate"] += 1
                    return False

                conn.execute(
                    """INSERT INTO notices
                       (fingerprint, title, url, date_raw, source_platform,
                        type_tag, content, keyword_score, keyword_matches, matched, fields_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        fingerprint,
                        notice.get("title", ""),
                        notice.get("url", ""),
                        notice.get("date_raw", ""),
                        notice.get("source_platform", ""),
                        notice.get("type_tag", ""),
                        notice.get("content", ""),
                        json.dumps(notice.get("keyword_score", {}), ensure_ascii=False),
                        json.dumps(notice.get("keyword_matches", []), ensure_ascii=False),
                        1 if notice.get("matched") else 0,
                        json.dumps(notice.get("fields", {}), ensure_ascii=False),
                    ),
                )
                conn.commit()
                self.stats["new"] += 1
                return True
        except sqlite3.IntegrityError:
            self.stats["duplicate"] += 1
            return False
        except Exception as e:
            self.stats["error"] += 1
            return False

    def get_today_new(self, matched_only=False):
        """获取今日新增公告"""
        today = datetime.now().strftime("%Y-%m-%d")
        with self._get_conn() as conn:
            conn.row_factory = sqlite3.Row
            sql = "SELECT * FROM notices WHERE date(created_at) = ?"
            params = [today]
            if matched_only:
                sql += " AND matched = 1"
            sql += " ORDER BY created_at DESC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def get_unpushed(self):
        """获取未推送的公告"""
        with self._get_conn() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM notices WHERE is_pushed = 0 AND matched = 1 ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_pushed(self, notice_ids):
        """标记为已推送"""
        if not notice_ids:
            return
        with self._get_conn() as conn:
            conn.executemany(
                "UPDATE notices SET is_pushed = 1 WHERE id = ?",
                [(nid,) for nid in notice_ids],
            )
            conn.commit()

    def get_stats(self):
        """获取统计信息"""
        with self._get_conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM notices").fetchone()[0]
            matched = conn.execute("SELECT COUNT(*) FROM notices WHERE matched = 1").fetchone()[0]
            today = datetime.now().strftime("%Y-%m-%d")
            today_new = conn.execute(
                "SELECT COUNT(*) FROM notices WHERE date(created_at) = ?", (today,)
            ).fetchone()[0]
            return {"total": total, "matched": matched, "today_new": today_new}
