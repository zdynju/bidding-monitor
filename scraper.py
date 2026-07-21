"""
招投标监控系统 - Playwright 多平台采集器

统一使用 Playwright 采集招标公告，输出结构化 JSON。
"""

import json
import sys
import time
import random
import re
import hashlib
from datetime import datetime

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from config import (
    PLATFORMS, CORE_KEYWORDS,
    BROWSER_HEADLESS, BROWSER_TIMEOUT,
    VIEWPORT_WIDTH, VIEWPORT_HEIGHT,
)
from db import BiddingDB

# 请求延迟范围（秒）
DELAY_MIN, DELAY_MAX = 2.0, 5.0


class BiddingScraper:
    """多平台招投标信息采集器"""

    def __init__(self, headless=BROWSER_HEADLESS):
        self.headless = headless
        self.db = BiddingDB()
        self.results = []

    # ============================================================
    # 主流程
    # ============================================================

    def run(self, platforms=None):
        """主入口"""
        if platforms is None:
            platforms = [p for p in PLATFORMS if p.get("enabled", True)]

        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 开始采集 {len(platforms)} 个平台",
              file=sys.stderr)

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=self.headless,
                args=["--no-sandbox", "--disable-dev-shm-usage",
                      "--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                locale="zh-CN",
            )
            page = context.new_page()

            for platform in platforms:
                try:
                    handler = self._get_handler(platform["key"])
                    handler(page, platform)
                except Exception as e:
                    print(f"[ERROR] {platform['name']}: {e}", file=sys.stderr)

            browser.close()

        self._save_results()
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 完成: "
              f"采集 {len(self.results)} 条, 新增 {self.db.stats['new']} 条",
              file=sys.stderr)
        return self.results

    def _get_handler(self, key):
        """获取平台专属处理器"""
        handlers = {
            "yangzhou_zfcg": self._scrape_yangzhou_zfcg,
            "hanjiang_gov": self._scrape_hanjiang,
            "jiangsu_zfcg": self._scrape_jiangsu_zfcg,
            "zbcg_js": self._scrape_zbcg_js,
        }
        return handlers.get(key, self._scrape_generic)

    # ============================================================
    # 扬州市政府采购网
    # 首页即列表页，公告链接特征: href 包含 "art_"
    # ============================================================

    def _scrape_yangzhou_zfcg(self, page, platform):
        """采集扬州市政府采购网"""
        base_url = platform["base_url"]
        page.goto(platform["list_url"], wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)  # 等页面完整加载

        # 找所有 art_ 链接（公告详情页）
        links = page.query_selector_all("a[href*='art_']")
        print(f"[INFO] 扬州市政府采购网: 找到 {len(links)} 个公告链接", file=sys.stderr)

        seen_urls = set()
        candidates = []  # 先收集所有公告，做标题关键词匹配
        for link in links:
            try:
                title = (link.inner_text() or "").strip()
                href = link.get_attribute("href") or ""

                if not title or len(title) < 4:
                    continue
                if href in seen_urls:
                    continue
                seen_urls.add(href)

                # 补全 URL
                if href.startswith("/"):
                    url = base_url.rstrip("/") + href
                else:
                    url = href

                # 从父元素或相邻元素提取类型标签和日期
                parent_text = ""
                try:
                    parent = link.evaluate(
                        "el => el.parentElement?.innerText || ''"
                    )
                    if parent:
                        parent_text = parent[:500]
                except Exception:
                    pass

                # 提取公告类型: [xxx公告]
                type_tag = ""
                type_match = re.search(r"\[(.+?公告)\]", parent_text)
                if type_match:
                    type_tag = type_match.group(1)

                # 提取日期
                date_str = ""
                date_match = re.search(
                    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", parent_text
                )
                if date_match:
                    date_str = date_match.group(1)

                notice = {
                    "title": title,
                    "url": url,
                    "date_raw": date_str,
                    "type_tag": type_tag,
                    "source_platform": platform["name"],
                }
                candidates.append(notice)
            except Exception as e:
                continue

        print(f"[INFO] 扬州市政府采购网: 收集到 {len(candidates)} 条候选公告", file=sys.stderr)

        # 先做标题关键词匹配，再对有匹配的访问详情页
        matched_urls = set()
        matched = []
        unmatched = []
        for n in candidates:
            if self._title_match_keywords(n["title"]):
                matched.append(n)
                matched_urls.add(n["url"])
            else:
                unmatched.append(n)
        print(f"[INFO] 标题关键词命中: {len(matched)} 条, 非命中: {len(unmatched)} 条", file=sys.stderr)

        # 非命中的直接入库（只有标题，无详情）
        for notice in unmatched:
            self._process(notice)

        # 命中的访问详情页后再入库
        for notice in matched:
            self._random_delay()
            self._fetch_detail(page, notice, platform)
            self._process(notice)

    # ============================================================
    # 江苏招标采购网
    # 结构: ul.txtList > li > a > span.bidLink + span.bidLink2 + span.bidDate
    # ============================================================

    def _scrape_zbcg_js(self, page, platform):
        """采集江苏招标采购网"""
        base_url = platform["base_url"]
        page.goto(platform["list_url"], wait_until="domcontentloaded", timeout=15000)

        links = page.query_selector_all("ul.txtList li a")
        print(f"[INFO] 江苏招标采购网: 找到 {len(links)} 个公告链接", file=sys.stderr)

        candidates = []
        for link in links:
            try:
                href = link.get_attribute("href") or ""
                title_el = link.query_selector("span.bidLink")
                title = (title_el.inner_text() or "").strip() if title_el else ""
                region_el = link.query_selector("span.bidLink2")
                region = (region_el.inner_text() or "").strip() if region_el else ""
                date_el = link.query_selector("span.bidDate")
                date_str = (date_el.inner_text() or "").strip() if date_el else ""

                if not title:
                    continue

                if href.startswith("http"):
                    url = href
                elif href.startswith("/"):
                    url = base_url.rstrip("/") + href
                else:
                    url = base_url.rstrip("/") + "/" + href

                candidates.append({
                    "title": title,
                    "url": url,
                    "date_raw": date_str,
                    "type_tag": "",
                    "source_platform": platform["name"],
                    "fields": {"location": region},
                })
            except Exception:
                continue

        # 标题关键词匹配后，只对命中的访问详情页
        matched = []
        unmatched = []
        for n in candidates:
            if self._title_match_keywords(n["title"]):
                matched.append(n)
            else:
                unmatched.append(n)
        print(f"[INFO] 江苏招标采购网: 标题命中 {len(matched)} 条, 非命中 {len(unmatched)} 条", file=sys.stderr)

        # 非命中的直接入库（无详情）
        for notice in unmatched:
            self._process(notice)

        # 命中的尝试访问详情页（部分需登录）
        for notice in matched:
            self._random_delay()
            self._fetch_detail(page, notice, platform)
            self._process(notice)

    # ============================================================
    # 江苏政府采购网 (SPA - 暂时跳过)
    # ============================================================

    def _scrape_jiangsu_zfcg(self, page, platform):
        """采集江苏政府采购网 - SPA 需要登录，暂未实现"""
        print(f"[SKIP] 江苏政府采购网: SPA登录态未解决，跳过", file=sys.stderr)
        return []

    # ============================================================
    # 邗江区人民政府网 (超时 - 暂时跳过)
    # ============================================================

    def _scrape_hanjiang(self, page, platform):
        """采集邗江区人民政府网 - 超时不可用，跳过"""
        print(f"[SKIP] 邗江区人民政府网: 连接超时，跳过", file=sys.stderr)
        return []

    # ============================================================
    # 通用采集器（降级方案）
    # ============================================================

    def _scrape_generic(self, page, platform):
        """通用采集：扫描页面所有链接"""
        base_url = platform["base_url"]
        try:
            page.goto(platform["list_url"], wait_until="domcontentloaded", timeout=15000)
        except Exception:
            return []

        links = page.query_selector_all("a[href]")
        notices = []
        seen = set()

        for link in links:
            try:
                title = (link.inner_text() or "").strip()
                href = link.get_attribute("href") or ""

                if not title or len(title) < 6:
                    continue
                # 过滤导航链接
                skip = ["首页", "关于", "联系", "登录", "注册", "返回", "更多",
                        "上一页", "下一页", "版权", "隐私"]
                if any(w in title for w in skip) and len(title) < 10:
                    continue

                if href.startswith("/"):
                    url = base_url.rstrip("/") + href
                elif href.startswith("http"):
                    url = href
                else:
                    url = base_url.rstrip("/") + "/" + href

                if url in seen:
                    continue
                seen.add(url)

                notice = {
                    "title": title,
                    "url": url,
                    "date_raw": "",
                    "type_tag": "",
                    "source_platform": platform["name"],
                }
                notices.append(notice)
            except Exception:
                continue

        # 访问详情页（限制数量）
        for notice in notices[:30]:
            self._random_delay()
            self._fetch_detail(page, notice, platform)
            self._process(notice)

        print(f"[INFO] {platform['name']}: 通用模式找到 {len(notices)} 条",
              file=sys.stderr)

    # ============================================================
    # 详情页采集
    # ============================================================

    def _fetch_detail(self, page, notice, platform):
        """访问公告详情页，提取正文和结构化字段"""
        url = notice.get("url", "")
        if not url:
            return

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            time.sleep(1)
        except Exception:
            return

        # 提取标题（详情页的更准确）
        try:
            for sel in ["h1", ".bt", ".title", ".article-title"]:
                el = page.query_selector(sel)
                if el:
                    detail_title = (el.inner_text() or "").strip()
                    if detail_title and len(detail_title) > 4:
                        notice["title"] = detail_title
                        break
        except Exception:
            pass

        # 提取正文
        content = ""
        try:
            for sel in ["#content", ".content", ".article-content",
                        ".TRS_Editor", ".article", "body"]:
                el = page.query_selector(sel)
                if el:
                    content = (el.inner_text() or "").strip()
                    if content and len(content) > 50:
                        break
        except Exception:
            pass

        notice["content"] = content[:5000] if content else ""

        # 提取结构化字段
        self._extract_fields(notice, content)

    def _extract_fields(self, notice, content):
        """从内容中提取结构化字段"""
        if not content:
            return

        fields = {}
        patterns = {
            "project_no": r"(?:项目|采购)(?:编号|号)[：:\s]*([A-Za-z0-9\-]+)",
            "budget": r"(?:预算|预算金额|采购预算|项目预算)[：:\s]*(\d+\.?\d*)\s*(?:万元|元)",
            "purchaser": r"(?:采购人|采购单位|招标人|招标单位|采购人名称)[：:\s]*([^；;。\n]{4,40})",
            "deadline": r"(?:截止时间|投标截止|响应截止|开标时间|获取截止)[：:\s]*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?)",
            "contact": r"(?:联系人)[：:\s]*([^；;。\n]{2,10})",
            "phone": r"(?:电话|联系电话)[：:\s]*(\d[\d\-]{7,15})",
            "location": r"(?:地点|地址|项目实施地点|交货地点)[：:\s]*([^；;。\n]{4,50})",
        }

        for key, pattern in patterns.items():
            match = re.search(pattern, content)
            if match:
                fields[key] = match.group(1).strip()

        # 保留已有的 fields
        existing = notice.get("fields", {})
        existing.update(fields)
        notice["fields"] = existing

    # ============================================================
    # 处理、去重、入库
    # ============================================================

    def _process(self, notice):
        """处理单条公告"""
        title = notice.get("title", "")
        content = notice.get("content", "")

        # 关键词匹配
        keyword_score = self._match_keywords(title, content)
        notice["keyword_score"] = keyword_score
        notice["matched"] = any(k in CORE_KEYWORDS for k in keyword_score)

        # 唯一指纹（用URL保证唯一性）
        notice["fingerprint"] = hashlib.md5(
            f"{notice.get('url','')}".encode()
        ).hexdigest()[:16]

        # 入库
        is_new = self.db.insert(notice)
        notice["is_new"] = is_new
        if is_new:
            self.results.append(notice)

    def _title_match_keywords(self, title):
        """仅对标题做关键词匹配（快速初筛）"""
        title_lower = title.lower()
        for kw in CORE_KEYWORDS:
            if kw.lower() in title_lower:
                return True
        return False

    def _match_keywords(self, title, content):
        """关键词匹配"""
        combined = (title + " " + (content or "")).lower()
        scores = {}
        for kw in CORE_KEYWORDS:
            if kw.lower() in combined:
                weight = 3 if kw.lower() in title.lower() else 1
                scores[kw] = combined.lower().count(kw.lower()) * weight
        return scores

    # ============================================================
    # 输出
    # ============================================================

    def _save_results(self):
        """保存结果"""
        output = {
            "timestamp": datetime.now().isoformat(),
            "total": len(self.results),
            "new": self.db.stats.get("new", 0),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "date_raw": r.get("date_raw", ""),
                    "source_platform": r.get("source_platform", ""),
                    "type_tag": r.get("type_tag", ""),
                    "matched": r.get("matched", False),
                    "keyword_score": r.get("keyword_score", {}),
                    "fields": r.get("fields", {}),
                    "content_snippet": (r.get("content", "") or "")[:300],
                }
                for r in self.results
            ],
        }

        # stdout 输出 JSON
        print(json.dumps(output, ensure_ascii=False))

        # 保存到文件
        from pathlib import Path
        Path("output").mkdir(exist_ok=True)
        with open("output/latest_results.json", "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

    def _random_delay(self):
        time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def main():
    import argparse
    parser = argparse.ArgumentParser(description="招投标信息采集器")
    parser.add_argument("--platform", "-p", type=str, default=None,
                        help="指定平台 (yangzhou_zfcg, zbcg_js)")
    parser.add_argument("--debug", action="store_true",
                        help="显示浏览器窗口")
    args = parser.parse_args()

    if args.platform:
        platforms = [p for p in PLATFORMS if p["key"] == args.platform]
        if not platforms:
            print(f"未知平台: {args.platform}", file=sys.stderr)
            sys.exit(1)
    else:
        platforms = None  # run() 会取 enabled 的

    headless = not args.debug
    scraper = BiddingScraper(headless=headless)
    scraper.run(platforms)


if __name__ == "__main__":
    main()
