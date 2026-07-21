"""
招投标监控系统 - 配置文件
"""

# ============================================================
# 目标平台配置
# ============================================================

PLATFORMS = [
    {
        "name": "扬州市政府采购网",
        "key": "yangzhou_zfcg",
        "base_url": "https://zfcg.yangzhou.gov.cn",
        # 首页即公告列表，公告链接包含 art_
        "list_url": "https://zfcg.yangzhou.gov.cn/",
        # 从页面文本中提取公告类型标签的正则
        # 页面结构: [标签] <a href="...art_...">标题</a> 日期
        "list_selectors": {
            "container": "a[href*='art_']",
            "extract_mode": "homepage_links",
        },
        "detail_selectors": {
            "title": "h1, .bt, .title",
            "content": "#content, .content, .article-content, .TRS_Editor",
            "table_rows": "table tr",
        },
        "page_type": "static",
        "engine": "requests",  # 用 requests+BS4，不用 Playwright
    },
    {
        "name": "邗江区人民政府网",
        "key": "hanjiang_gov",
        "base_url": "https://www.hj.gov.cn",
        "list_url": "https://www.hj.gov.cn/zfxxgk/fdzdgknr/zfcg/index.html",
        # 暂时超时不可用，后续再调试
        "enabled": False,
        "list_selectors": {
            "container": ".list li, .newslist li",
            "title": "a",
            "date": "span.date, .time",
            "link": "a",
        },
        "detail_selectors": {
            "title": "h1, .title",
            "content": "#content, .article-content",
        },
        "page_type": "static",
    },
    {
        "name": "江苏政府采购网",
        "key": "jiangsu_zfcg",
        "base_url": "https://jszfcg.jsczt.cn",
        "list_url": "https://jszfcg.jsczt.cn/jszc/login",
        # SPA 云平台，登录后才能看到公告列表
        # 需要先研究其公开 API 接口
        "enabled": False,
        "list_selectors": {},
        "detail_selectors": {},
        "page_type": "spa",
        "spa_wait_selector": ".notice-list, .el-table",
        "spa_wait_timeout": 30000,
    },
    {
        "name": "江苏招标采购网",
        "key": "zbcg_js",
        "base_url": "http://www.zbcg-js.cn",
        "list_url": "http://www.zbcg-js.cn/",
        # 实际结构: ul.txtList > li > a > span.bidLink(标题) + span.bidLink2(地区) + span.bidDate(日期)
        "list_selectors": {
            "container": "ul.txtList li a",
            "title": "span.bidLink",
            "region": "span.bidLink2",
            "date": "span.bidDate",
            "extract_mode": "spans_in_link",
        },
        "detail_selectors": {
            "title": "h1, .title",
            "content": ".content, .article, #content",
        },
        "page_type": "static",
    },
]

# ============================================================
# 关键词配置
# ============================================================

# 核心关键词 - 必须包含至少一个才算命中
CORE_KEYWORDS = [
    "无人机",
    "UAV",
    "unmanned aerial vehicle",
    "多旋翼",
    "固定翼无人机",
    "无人飞行器",
    "航拍无人机",
    "测绘无人机",
    "巡检无人机",
    "植保无人机",
    "无人机系统",
    "反无人机",
    "无人机反制",
    "无人机防御",
    "无人航空器",
    "低空",
]

# 辅助关键词 - 与核心关键词组合出现时提高权重
AUX_KEYWORDS = [
    "采购",
    "招标",
    "服务",
    "设备",
    "系统",
    "平台",
    "监测",
    "巡查",
    "应急",
    "救援",
    "消防",
    "环保",
    "农业",
    "公安",
    "城管",
]

# ============================================================
# 地区过滤
# ============================================================

# 关注的地区关键词（用于在公告内容中额外匹配）
REGION_KEYWORDS = [
    "扬州", "邗江", "广陵", "江都", "仪征", "高邮", "宝应",
    "江苏",
]

# ============================================================
# 采集配置
# ============================================================

# 每次采集的最大翻页数
MAX_PAGES_PER_SITE = 5

# 请求间隔（秒），避免被封
REQUEST_DELAY_MIN = 2.0
REQUEST_DELAY_MAX = 5.0

# 浏览器配置
BROWSER_HEADLESS = True  # 无头模式运行
BROWSER_TIMEOUT = 60000  # 毫秒
VIEWPORT_WIDTH = 1920
VIEWPORT_HEIGHT = 1080

# 代理配置（政府网站直连，其他走代理）
PROXY_SERVER = "http://127.0.0.1:7897"
PROXY_BYPASS = "*.gov.cn, localhost, 127.0.0.1, 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, ::1"

# ============================================================
# 数据库配置
# ============================================================

DATABASE_PATH = "output/bidding.db"

# ============================================================
# 推送配置
# ============================================================

# 企业微信机器人 Webhook（需要填入你自己的）
WECOM_BOT_WEBHOOK = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY_HERE"

# 日报输出路径
DAILY_REPORT_PATH = "output/daily_report_{date}.md"
