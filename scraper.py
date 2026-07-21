"""
招投标监控系统 - Playwright 多平台采集器

统一使用 Playwright 采集四个平台的招标公告。
输出结构化 JSON，供 WorkBuddy 消费。
"""

import json
import sys
import time
import random
import re
import hashlib
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from config import (
    PLATFORMS, CORE_KEYWORDS, AUX_KEYWORDS, REGION_KEYWORDS,
    MAX_PAGES_PER_SITE, REQUEST_DELAY_MIN, REQUEST_DELAY_MAX,
    BROWSER_HEADLESS, BROWSER_TIMEOUT, VIEWPORT_WIDTH, VIEWPORT_HEIGHT,
)
from db import BiddingDB


class BiddingScraper:
    """多平台招投标信息采集器"""

    def __init__(self, headless=BROWSER_HEADLESS):
        self.headless = headless
        self.db = BiddingDB()
        self.results = []  # 本次采集的所有公告

    # ================================================================
    # 主流程
    # ================================================================

    def run(self, platforms=None):
        """主入口：采集指定平台，返回命中的公告列表"""
        if platforms is None:
            platforms = PLATFORMS

        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 开始采集，共 {len(platforms)} 个平台", file=sys.stderr)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            context = browser.new_context(
                viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            # 隐藏自动化特征
            context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => false });
            """)

            page = context.new_page()
            page.set_default_timeout(BROWSER_TIMEOUT)

            for platform in platforms:
                try:
                    self._scrape_platform(page, platform)
                except Exception as e:
                    print(f"[ERROR] {platform['name']}: {e}", file=sys.stderr)
                    continue

            browser.close()

        # 输出去重后的结构化结果
        self._output_results()
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 采集完成，"
              f"共采集 {len(self.results)} 条，新增 {self.db.stats['new']} 条",
              file=sys.stderr)

        return self.results

    # ================================================================
    # 单平台采集
    # ================================================================

    def _scrape_platform(self, page, platform):
        """采集单个平台"""
        name = platform["name"]
        print(f"[INFO] 正在采集: {name}", file=sys.stderr)

        list_url = platform["list_url"]
        page_type = platform.get("page_type", "static")

        try:
            page.goto(list_url, wait_until="domcontentloaded")
        except Exception as e:
            print(f"[WARN] {name} 首页加载失败: {e}", file=sys.stderr)
            return

        self._random_delay()

        # SPA 页面需要额外等待
        if page_type == "spa":
            self._wait_for_spa(page, platform)

        # 尝试自动发现公告列表区域
        notices = self._extract_notice_list(page, platform)

        if not notices:
            # 降级方案：尝试获取页面全部文本，看是否有公告内容
            print(f"[WARN] {name}: 未通过选择器找到公告列表，尝试自动发现", file=sys.stderr)
            notices = self._auto_discover_notices(page, platform)

        print(f"[INFO] {name}: 列表页找到 {len(notices)} 条公告候选", file=sys.stderr)

        # 逐条访问详情页提取完整信息
        for i, notice in enumerate(notices[:50]):  # 最多50条
            if i >= MAX_PAGES_PER_SITE * 20:
                break
            self._random_delay()
            detail = self._fetch_detail(page, notice, platform)
            if detail:
                self._process_notice(detail, platform)

    def _wait_for_spa(self, page, platform):
        """等待SPA页面完成渲染"""
        wait_selector = platform.get("spa_wait_selector", ".content, .list, .main")
        timeout = platform.get("spa_wait_timeout", 15000)

        try:
            page.wait_for_selector(wait_selector, timeout=timeout)
            print(f"[INFO] SPA 页面渲染完成", file=sys.stderr)
        except PlaywrightTimeout:
            print(f"[WARN] SPA 页面等待超时，尝试继续...", file=sys.stderr)

        # 额外等待网络请求完成
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except PlaywrightTimeout:
            pass

    # ================================================================
    # 列表页提取
    # ================================================================

    def _extract_notice_list(self, page, platform):
        """从列表页提取公告条目"""
        selectors = platform["list_selectors"]
        notices = []

        # 策略1: 使用配置的选择器
        container_sel = selectors.get("container", "li, tr")
        for sel in container_sel.split(","):
            sel = sel.strip()
            if not sel:
                continue
            try:
                elements = page.query_selector_all(sel)
                if elements and len(elements) > 3:
                    for el in elements:
                        notice = self._parse_list_item(el, selectors, platform)
                        if notice and notice.get("title") and notice.get("url"):
                            notices.append(notice)
                    if len(notices) > 3:
                        break  # 找到足够的条目就停止尝试其他选择器
            except Exception:
                continue

        return notices

    def _parse_list_item(self, element, selectors, platform):
        """解析单个列表项"""
        try:
            base_url = platform["base_url"]

            # 提取标题和链接
            link_sel = selectors.get("link", "a")
            link_el = element.query_selector(link_sel)
            if not link_el:
                return None

            title = (link_el.inner_text() or "").strip()
            href = link_el.get_attribute("href") or ""

            if not title or len(title) < 4:
                return None

            # 补全URL
            if href.startswith("/"):
                url = base_url.rstrip("/") + href
            elif href.startswith("http"):
                url = href
            elif href.startswith("./") or href.startswith("../"):
                url = base_url.rstrip("/") + "/" + href.lstrip("./")
            else:
                url = href

            # 提取日期
            date_str = ""
            date_sel = selectors.get("date", ".date, .time, span")
            for ds in date_sel.split(","):
                ds = ds.strip()
                if not ds:
                    continue
                try:
                    date_el = element.query_selector(ds)
                    if date_el:
                        date_str = (date_el.inner_text() or "").strip()
                        if date_str:
                            break
                except Exception:
                    continue

            # 如果没有专门的日期元素，从元素整体文本中提取日期
            if not date_str:
                full_text = (element.inner_text() or "")
                date_str = self._extract_date_from_text(full_text)

            # 提取公告类型标签
            type_tag = ""
            type_sel = selectors.get("type_tag", ".type, .tag, .category")
            if type_sel:
                for ts in type_sel.split(","):
                    ts = ts.strip()
                    if not ts:
                        continue
                    try:
                        type_el = element.query_selector(ts)
                        if type_el:
                            type_tag = (type_el.inner_text() or "").strip()
                            break
                    except Exception:
                        continue

            return {
                "title": title,
                "url": url,
                "date_raw": date_str,
                "type_tag": type_tag,
                "source_platform": platform["name"],
            }
        except Exception as e:
            return None

    def _auto_discover_notices(self, page, platform):
        """自动发现：扫描页面中所有链接，找出疑似公告的条目"""
        notices = []
        base_url = platform["base_url"]
        all_links = page.query_selector_all("a[href]")

        for link in all_links:
            try:
                title = (link.inner_text() or "").strip()
                href = link.get_attribute("href") or ""
                if not title or len(title) < 6:
                    continue
                # 过滤明显不是公告的链接（导航、页脚等常见词）
                skip_words = ["首页", "关于", "联系", "登录", "注册", "返回", "更多",
                              "上一页", "下一页", "首页", "末页", "版权", "隐私"]
                if any(w in title for w in skip_words) and len(title) < 10:
                    continue

                # 补全 URL
                if href.startswith("/"):
                    url = base_url.rstrip("/") + href
                elif href.startswith("http"):
                    url = href
                else:
                    url = href

                # 获取链接所在父元素的文本作为上下文
                parent_text = ""
                try:
                    parent = link.evaluate("el => el.parentElement?.innerText || ''")
                    if parent:
                        parent_text = parent[:200]
                except Exception:
                    pass

                date_str = self._extract_date_from_text(parent_text)

                notices.append({
                    "title": title,
                    "url": url,
                    "date_raw": date_str,
                    "type_tag": "",
                    "source_platform": platform["name"],
                })
            except Exception:
                continue

        # 按 URL 去重
        seen = set()
        unique = []
        for n in notices:
            if n["url"] not in seen:
                seen.add(n["url"])
                unique.append(n)
        return unique

    # ================================================================
    # 详情页提取
    # ================================================================

    def _fetch_detail(self, page, notice, platform):
        """访问公告详情页，提取完整信息"""
        url = notice.get("url")
        if not url:
            return None

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
        except Exception:
            return None

        # SPA 页面等待
        if platform.get("page_type") == "spa":
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except PlaywrightTimeout:
                pass

        detail_selectors = platform.get("detail_selectors", {})

        # 提取标题
        title = notice.get("title", "")
        title_sel = detail_selectors.get("title", "h1, .title, .bt")
        try:
            for sel in title_sel.split(","):
                sel = sel.strip()
                if not sel:
                    continue
                el = page.query_selector(sel)
                if el:
                    title = (el.inner_text() or "").strip()
                    if title and len(title) > 2:
                        break
        except Exception:
            pass

        # 提取正文内容
        content = ""
        content_sel = detail_selectors.get("content", "#content, .content, .article-content, .con")
        try:
            for sel in content_sel.split(","):
                sel = sel.strip()
                if not sel:
                    continue
                el = page.query_selector(sel)
                if el:
                    content = (el.inner_text() or "").strip()
                    if content and len(content) > 20:
                        break
        except Exception:
            pass

        # 如果通过选择器没拿到内容，取 body 文本
        if not content:
            try:
                body = page.query_selector("body")
                if body:
                    content = (body.inner_text() or "").strip()
            except Exception:
                pass

        # 提取结构化字段
        fields = self._extract_structured_fields(content, page)

        notice.update({
            "title": title,
            "content": content[:5000],  # 限制长度
            "fields": fields,
            "fetched_at": datetime.now().isoformat(),
        })
        return notice

    def _extract_structured_fields(self, content, page):
        """从公告正文中提取结构化字段"""
        fields = {}

        patterns = {
            "project_no": r"(?:项目|采购)(?:编号|号)[：:\s]*([A-Za-z0-9\-]+)",
            "budget": r"(?:预算|预算金额|采购预算)[：:\s]*(\d+\.?\d*)\s*(?:万元|元)",
            "purchaser": r"(?:采购人|采购单位|招标人|招标单位)[：:\s]*([^；;。\n]{4,40})",
            "deadline": r"(?:截止时间|投标截止|响应截止|开标时间)[：:\s]*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?).*?(\d{1,2}:\d{2})?",
            "contact": r"(?:联系人)[：:\s]*([^；;。\n]{2,10})",
            "phone": r"(?:电话|联系电话|联系方式)[：:\s]*(\d[\d\-]{7,15})",
            "location": r"(?:地点|地址|项目实施地点|交货地点)[：:\s]*([^；;。\n]{4,50})",
        }

        for key, pattern in patterns.items():
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                fields[key] = match.group(1).strip()

        return fields

    # ================================================================
    # 处理和输出
    # ================================================================

    def _process_notice(self, notice, platform):
        """处理单条公告：关键词匹配、去重、入库"""
        title = notice.get("title", "")
        content = notice.get("content", "")

        # 关键词匹配
        keyword_score = self._match_keywords(title, content)
        notice["keyword_score"] = keyword_score
        notice["keyword_matches"] = list(keyword_score.keys())

        # 如果核心关键词一个都没命中且不是全量模式, 跳过
        # 注意：这里先不过滤，全部入库再由 WorkBuddy AI 做精细筛选
        notice["matched"] = any(kw in CORE_KEYWORDS for kw in keyword_score)

        # 生成唯一指纹
        notice["fingerprint"] = self._generate_fingerprint(notice)

        # 入库（自动去重）
        is_new = self.db.insert(notice)
        notice["is_new"] = is_new

        if is_new:
            self.results.append(notice)

    def _match_keywords(self, title, content):
        """关键词匹配打分"""
        combined = (title + " " + content).lower()
        scores = {}

        for kw in CORE_KEYWORDS:
            if kw.lower() in combined:
                count = combined.count(kw.lower())
                # 标题中出现权重更高
                weight = 3 if kw.lower() in title.lower() else 1
                scores[kw] = count * weight

        for kw in AUX_KEYWORDS:
            if kw in combined:
                scores[kw] = scores.get(kw, 0) + 0.5

        return scores

    def _generate_fingerprint(self, notice):
        """生成去重指纹：标题+平台+日期的哈希"""
        key = f"{notice.get('title','')}|{notice.get('source_platform','')}|{notice.get('date_raw','')}"
        return hashlib.md5(key.encode()).hexdigest()[:16]

    def _output_results(self):
        """输出结果到 JSON 文件"""
        output_path = Path("output")
        output_path.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        result_file = output_path / f"bidding_results_{timestamp}.json"

        output_data = {
            "timestamp": datetime.now().isoformat(),
            "total": len(self.results),
            "new": sum(1 for r in self.results if r.get("is_new")),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "date_raw": r.get("date_raw", ""),
                    "source_platform": r.get("source_platform", ""),
                    "keyword_score": r.get("keyword_score", {}),
                    "keyword_matches": r.get("keyword_matches", []),
                    "matched": r.get("matched", False),
                    "fields": r.get("fields", {}),
                    "type_tag": r.get("type_tag", ""),
                }
                for r in self.results
            ],
        }

        with open(result_file, "w", encoding="utf-8") as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(json.dumps(output_data, ensure_ascii=False), file=sys.stdout)

        # 同时保存最新结果的快捷路径
        latest_file = output_path / "latest_results.json"
        with open(latest_file, "w", encoding="utf-8") as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)

        print(f"[INFO] 结果已保存到 {result_file}", file=sys.stderr)

    def _random_delay(self):
        """随机延迟，降低反爬检测"""
        delay = random.uniform(REQUEST_DELAY_MIN, REQUEST_DELAY_MAX)
        time.sleep(delay)

    @staticmethod
    def _extract_date_from_text(text):
        """从文本中提取日期"""
        patterns = [
            r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})",
            r"(\d{4}年\d{1,2}月\d{1,2}日)",
            r"(\d{1,2}月\d{1,2}日)",
        ]
        for p in patterns:
            match = re.search(p, text)
            if match:
                return match.group(1)
        return ""


def main():
    """命令行入口"""
    import argparse

    parser = argparse.ArgumentParser(description="招投标信息采集器")
    parser.add_argument("--platform", "-p", type=str, default=None,
                        help="指定采集平台 key (yangzhou_zfcg, hanjiang_gov, jiangsu_zfcg, zbcg_js)，默认全部")
    parser.add_argument("--headless", type=bool, default=BROWSER_HEADLESS,
                        help="是否使用无头模式")
    parser.add_argument("--debug", action="store_true",
                        help="调试模式，显示浏览器窗口")
    args = parser.parse_args()

    # 确定要采集的平台
    if args.platform:
        platforms = [p for p in PLATFORMS if p["key"] == args.platform]
        if not platforms:
            print(f"未知平台: {args.platform}", file=sys.stderr)
            print(f"可用平台: {[p['key'] for p in PLATFORMS]}", file=sys.stderr)
            sys.exit(1)
    else:
        platforms = PLATFORMS

    scraper = BiddingScraper(headless=args.debug is False)
    results = scraper.run(platforms)

    # 输出统计信息
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"采集完成统计:", file=sys.stderr)
    print(f"  总采集数: {len(results)}", file=sys.stderr)
    print(f"  新增数量: {scraper.db.stats.get('new', 0)}", file=sys.stderr)
    print(f"  命中关键词: {sum(1 for r in results if r.get('matched'))}", file=sys.stderr)


if __name__ == "__main__":
    main()
