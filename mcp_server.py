"""
招投标监控 MCP Server

以 MCP 协议暴露采集能力，供 WorkBuddy 远程调用。
运行: python3 mcp_server.py
默认监听 0.0.0.0:8765，WorkBuddy 通过 MCP SSE 连接。
"""

import json
import sys
import time
import random
import re
import hashlib
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from mcp.server.fastmcp import FastMCP

from config import PLATFORMS, CORE_KEYWORDS
from db import BiddingDB

# ============================================================
# 初始化
# ============================================================

mcp = FastMCP(
    name="bidding-monitor",
    instructions="无人机招投标信息采集服务。覆盖扬州市政府采购网、邗江区人民政府网、江苏政府采购网、江苏招标采购网四个平台。",
)

db = BiddingDB()

# requests session (用于静态站点)
req_session = requests.Session()
req_session.trust_env = False
req_session.headers.update({
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
})


# ============================================================
# 内部采集函数（复用 scraper.py 的逻辑）
# ============================================================

def _random_delay():
    time.sleep(random.uniform(1.0, 3.0))


def _title_match_keywords(title):
    """标题关键词匹配"""
    title_lower = title.lower()
    return any(kw.lower() in title_lower for kw in CORE_KEYWORDS)


def _generate_fingerprint(notice):
    return hashlib.md5(notice.get('url', '').encode()).hexdigest()[:16]


def _process_notice(notice):
    """入库并返回是否新增"""
    notice['fingerprint'] = _generate_fingerprint(notice)
    is_new = db.insert(notice)
    notice['is_new'] = is_new
    return is_new


# ---- 扬州市政府采购网 (requests+BS4) ----

def _scrape_yangzhou():
    """采集扬州市政府采购网。静态JSP，用requests即可。"""
    platform = [p for p in PLATFORMS if p['key'] == 'yangzhou_zfcg'][0]
    base_url = platform['base_url']
    results = []

    resp = req_session.get(base_url + '/', timeout=15)
    resp.encoding = 'utf-8'
    soup = BeautifulSoup(resp.text, 'html.parser')

    candidates = []
    for a in soup.find_all('a', href=re.compile(r'art_')):
        title = a.get_text(strip=True)
        href = a.get('href', '')
        if not title or len(title) < 4:
            continue
        url = base_url.rstrip('/') + href if href.startswith('/') else href
        parent_text = a.parent.get_text(strip=True) if a.parent else ''
        type_tag = re.search(r'\[(.+?公告)\]', parent_text)
        date_str = re.search(r'(\d{4}-\d{2}-\d{2})', parent_text)

        candidates.append({
            'title': title, 'url': url,
            'date_raw': date_str.group(1) if date_str else '',
            'type_tag': type_tag.group(1) if type_tag else '',
            'source_platform': platform['name'],
        })

    matched, unmatched = [], []
    for n in candidates:
        (matched if _title_match_keywords(n['title']) else unmatched).append(n)

    # 命中：获取详情
    for notice in matched:
        _random_delay()
        try:
            dr = req_session.get(notice['url'], timeout=15)
            dr.encoding = 'utf-8'
            ds = BeautifulSoup(dr.text, 'html.parser')
            ut = ds.find('ucaptitle')
            if ut:
                notice['title'] = ut.get_text(strip=True)
            article = ds.select_one('.Article')
            content = article.get_text('\n', strip=True) if article else ''
            notice['content'] = content[:5000]
            full_text = notice['title'] + '\n' + content
            fields = {}
            for key, pat in [
                ('project_no', r'(?:项目编号|采购编号)[：:\s]*([A-Za-z0-9\-]+)'),
                ('budget', r'(?:预算金额|采购预算|项目预算|预算)[：:\s]*(\d+\.?\d*)\s*(?:万元|元)'),
                ('deadline', r'(\d{4}[-/]\d{1,2}[-/]\d{1,2}\s*\d{1,2}:\d{2})'),
            ]:
                m = re.search(pat, full_text)
                if m:
                    fields[key] = m.group(1).strip()
            notice['fields'] = fields
        except Exception as e:
            notice['content'] = ''
            notice['fields'] = {}

    # 入库
    for notice in unmatched:
        notice['matched'] = False
        notice['keyword_score'] = {}
        notice['content'] = ''
        notice['fields'] = {}
        _process_notice(notice)
        results.append(notice)

    for notice in matched:
        notice['matched'] = True
        combined = (notice['title'] + ' ' + notice.get('content', '')).lower()
        notice['keyword_score'] = {
            kw: combined.count(kw.lower())
            for kw in CORE_KEYWORDS if kw.lower() in combined
        }
        _process_notice(notice)
        results.append(notice)

    return {
        'platform': platform['name'],
        'total': len(results),
        'matched': len(matched),
        'results': results,
    }


# ---- 江苏招标采购网 (Playwright) ----

def _scrape_zbcg_js():
    """采集江苏招标采购网。静态页面但结构特殊，用Playwright更稳定。"""
    platform = [p for p in PLATFORMS if p['key'] == 'zbcg_js'][0]
    base_url = platform['base_url']
    results = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        context = browser.new_context(
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            locale='zh-CN',
        )
        page = context.new_page()
        page.goto(base_url, wait_until='domcontentloaded', timeout=15000)

        candidates = []
        for link in page.query_selector_all('ul.txtList li a'):
            try:
                href = link.get_attribute('href') or ''
                title_el = link.query_selector('span.bidLink')
                title = (title_el.inner_text() or '').strip() if title_el else ''
                region_el = link.query_selector('span.bidLink2')
                region = (region_el.inner_text() or '').strip() if region_el else ''
                date_el = link.query_selector('span.bidDate')
                date_str = (date_el.inner_text() or '').strip() if date_el else ''

                if not title:
                    continue
                url = href if href.startswith('http') else base_url.rstrip('/') + '/' + href.lstrip('/')

                candidates.append({
                    'title': title, 'url': url, 'date_raw': date_str,
                    'type_tag': '', 'source_platform': platform['name'],
                    'fields': {'location': region},
                })
            except Exception:
                continue

        browser.close()

    matched, unmatched = [], []
    for n in candidates:
        (matched if _title_match_keywords(n['title']) else unmatched).append(n)

    for notice in unmatched:
        notice['matched'] = False
        notice['keyword_score'] = {}
        notice['content'] = ''
        _process_notice(notice)
        results.append(notice)

    for notice in matched:
        notice['matched'] = True
        notice['keyword_score'] = {kw: 1 for kw in CORE_KEYWORDS if kw.lower() in notice['title'].lower()}
        notice['content'] = ''
        _process_notice(notice)
        results.append(notice)

    return {
        'platform': platform['name'],
        'total': len(results),
        'matched': len(matched),
        'results': results,
    }


# ---- 邗江区人民政府网 ----

def _scrape_hanjiang():
    """邗江区人民政府网 - 连接超时，暂时不可用"""
    return {
        'platform': '邗江区人民政府网',
        'total': 0,
        'matched': 0,
        'results': [],
        'error': '连接超时，暂时不可用',
    }


# ---- 江苏政府采购网 ----

def _scrape_jiangsu_zfcg():
    """江苏政府采购网 - SPA+需登录，暂时不可用"""
    return {
        'platform': '江苏政府采购网',
        'total': 0,
        'matched': 0,
        'results': [],
        'error': 'SPA平台需登录，暂时不可用',
    }


# ---- 详情获取 ----

def _fetch_detail_url(url):
    """根据URL自动判断来源并获取详情"""
    notice = {'url': url, 'title': url, 'matched': False, 'keyword_score': {}, 'fields': {}}

    if 'yangzhou.gov.cn' in url:
        try:
            dr = req_session.get(url, timeout=15)
            dr.encoding = 'utf-8'
            ds = BeautifulSoup(dr.text, 'html.parser')
            ut = ds.find('ucaptitle')
            if ut:
                notice['title'] = ut.get_text(strip=True)
            article = ds.select_one('.Article')
            content = article.get_text('\n', strip=True) if article else ''
            notice['content'] = content[:5000]
            full_text = notice['title'] + '\n' + content
            for key, pat in [
                ('project_no', r'(?:项目编号|采购编号)[：:\s]*([A-Za-z0-9\-]+)'),
                ('budget', r'(?:预算金额|采购预算|项目预算|预算)[：:\s]*(\d+\.?\d*)\s*(?:万元|元)'),
                ('deadline', r'(\d{4}[-/]\d{1,2}[-/]\d{1,2}\s*\d{1,2}:\d{2})'),
                ('purchaser', r'(?:采购人|采购单位|采购人名称)[：:\s]*([^；;。\n\xa0]{4,40})'),
                ('contact', r'(?:项目联系人|联系人)[：:\s]*([^；;。\n]{2,10})'),
                ('phone', r'(?:联系电话|电话)[：:\s]*(\d[\d\-]{7,15})'),
            ]:
                m = re.search(pat, full_text)
                if m:
                    notice['fields'][key] = m.group(1).strip()
            notice['matched'] = _title_match_keywords(notice['title'] + ' ' + content)
        except Exception as e:
            notice['content'] = f'获取失败: {e}'
    else:
        # 其他平台暂时不做详情获取
        notice['content'] = '该平台详情获取暂未实现'

    return notice


# ============================================================
# MCP 工具定义
# ============================================================

@mcp.tool()
def scan_all() -> str:
    """扫描全部四个平台，返回所有公告概览。结果包含标题、日期、URL和是否匹配无人机关键词。"""
    scrapers = {
        'yangzhou_zfcg': _scrape_yangzhou,
        'hanjiang_gov': _scrape_hanjiang,
        'jiangsu_zfcg': _scrape_jiangsu_zfcg,
        'zbcg_js': _scrape_zbcg_js,
    }

    all_results = []
    summary = []

    for key, scraper_fn in scrapers.items():
        try:
            result = scraper_fn()
            summary.append({
                'platform': result['platform'],
                'total': result['total'],
                'matched': result['matched'],
                'error': result.get('error'),
            })
            # 只返回命中关键词的公告（减少数据传输量）
            matched_items = [r for r in result['results'] if r.get('matched')]
            all_results.extend(matched_items)
        except Exception as e:
            summary.append({'platform': key, 'total': 0, 'matched': 0, 'error': str(e)})

    return json.dumps({
        'timestamp': datetime.now().isoformat(),
        'summary': summary,
        'matched_count': len(all_results),
        'matched_results': [
            {
                'title': r.get('title', ''),
                'url': r.get('url', ''),
                'date_raw': r.get('date_raw', ''),
                'source_platform': r.get('source_platform', ''),
                'type_tag': r.get('type_tag', ''),
                'keyword_score': r.get('keyword_score', {}),
                'fields': r.get('fields', {}),
            }
            for r in all_results
        ],
    }, ensure_ascii=False)


@mcp.tool()
def scan_platform(platform_key: str) -> str:
    """扫描指定平台。platform_key可选: yangzhou_zfcg, hanjiang_gov, jiangsu_zfcg, zbcg_js"""
    scrapers = {
        'yangzhou_zfcg': _scrape_yangzhou,
        'hanjiang_gov': _scrape_hanjiang,
        'jiangsu_zfcg': _scrape_jiangsu_zfcg,
        'zbcg_js': _scrape_zbcg_js,
    }

    if platform_key not in scrapers:
        return json.dumps({'error': f'未知平台: {platform_key}，可选: {list(scrapers.keys())}'}, ensure_ascii=False)

    try:
        result = scrapers[platform_key]()
        return json.dumps({
            'timestamp': datetime.now().isoformat(),
            'platform': result['platform'],
            'total': result['total'],
            'matched': result['matched'],
            'error': result.get('error'),
            'results': [
                {
                    'title': r.get('title', ''),
                    'url': r.get('url', ''),
                    'date_raw': r.get('date_raw', ''),
                    'type_tag': r.get('type_tag', ''),
                    'matched': r.get('matched', False),
                    'keyword_score': r.get('keyword_score', {}),
                    'fields': r.get('fields', {}),
                    'content_snippet': (r.get('content', '') or '')[:500],
                }
                for r in result['results']
            ],
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({'error': str(e)}, ensure_ascii=False)


@mcp.tool()
def get_detail(url: str) -> str:
    """获取指定公告URL的完整详情，包括正文、项目编号、预算、采购单位、截止时间、联系人等"""
    notice = _fetch_detail_url(url)
    return json.dumps({
        'url': url,
        'title': notice.get('title', ''),
        'content': (notice.get('content', '') or '')[:5000],
        'fields': notice.get('fields', {}),
        'matched': notice.get('matched', False),
    }, ensure_ascii=False)


@mcp.tool()
def get_stats() -> str:
    """获取采集统计信息：累计/今日/命中数量"""
    stats = db.get_stats()
    return json.dumps({
        'timestamp': datetime.now().isoformat(),
        **stats,
    }, ensure_ascii=False)


# ============================================================
# 启动
# ============================================================

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='招投标监控 MCP Server')
    parser.add_argument('--host', default='0.0.0.0', help='监听地址')
    parser.add_argument('--port', type=int, default=8765, help='监听端口')
    parser.add_argument('--transport', default='sse', choices=['sse', 'stdio'], help='传输方式')
    args = parser.parse_args()

    print(f'[MCP Server] 招投标监控服务启动中...', file=sys.stderr)
    print(f'[MCP Server] 地址: http://{args.host}:{args.port}', file=sys.stderr)
    print(f'[MCP Server] 传输: {args.transport}', file=sys.stderr)
    print(f'[MCP Server] 工具: scan_all, scan_platform, get_detail, get_stats', file=sys.stderr)

    if args.transport == 'sse':
        mcp.run(transport='sse', host=args.host, port=args.port)
    else:
        mcp.run(transport='stdio')
