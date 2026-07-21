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
        # 采购公告聚合列表页（JSP服务端渲染）
        "list_url": "https://zfcg.yangzhou.gov.cn/qtyy/zfcgwn/content/content.jsp",
        "list_params": {
            # bsxxid 需要通过浏览器首次访问获取, 这里设一个已知值
            # 如果失效, 访问首页从页面源码中提取新的 bsxxid
            "bsxxid": "1793867544792707073"
        },
        # 公告类型: gkzbgg=公开招标, jzxtpgg=竞争性谈判, jzxcgg=竞争性磋商
        "notice_types": ["gkzbgg", "jzxtpgg", "jzxcgg"],
        "list_selectors": {
            "container": ".content_list ul li, .cgxx-list li, table tr",
            "title": "a",
            "date": "span.date, .time, td:last-child",
            "link": "a",
            "type_tag": ".type, .tag",
        },
        "detail_selectors": {
            "title": "h1, .title, .bt",
            "content": "#content, .content, .article-content",
            "table_rows": "table tr",
        },
        "encoding": "utf-8",
        "page_type": "jsp",  # 传统服务端渲染
    },
    {
        "name": "邗江区人民政府网",
        "key": "hanjiang_gov",
        "base_url": "https://www.hj.gov.cn",
        # 政府采购栏目 - 需要确认具体路径
        "list_url": "https://www.hj.gov.cn/zfxxgk/fdzdgknr/zfcg/index.html",
        "notice_types": ["cggg", "zbgg"],
        "list_selectors": {
            "container": ".list ul li, .newslist li, .xxgk-list li",
            "title": "a",
            "date": "span.date, .time",
            "link": "a",
        },
        "detail_selectors": {
            "title": "h1, .title, .bt",
            "content": "#content, .article-content, .con",
        },
        "encoding": "utf-8",
        "page_type": "static",
    },
    {
        "name": "江苏政府采购网",
        "key": "jiangsu_zfcg",
        "base_url": "https://jszfcg.jsczt.cn",
        "list_url": "https://jszfcg.jsczt.cn/jszc/login",
        "notice_types": ["all"],
        "list_selectors": {
            # SPA页面, 选择器需要通过实际浏览器调试确认
            "container": ".notice-list li, .el-table__body tr, .list-item",
            "title": ".title, .name, a",
            "date": ".date, .time, .publish-time",
            "link": "a",
        },
        "detail_selectors": {
            "title": "h1, .title",
            "content": ".detail-content, .article-content",
        },
        "encoding": "utf-8",
        "page_type": "spa",  # 单页应用, 需要等待JS渲染
        "spa_wait_selector": ".notice-list, .el-table, .list-container, .home-page",
        "spa_wait_timeout": 30000,  # 毫秒
    },
    {
        "name": "江苏招标采购网",
        "key": "zbcg_js",
        "base_url": "http://www.zbcg-js.cn",
        "list_url": "http://www.zbcg-js.cn",
        "notice_types": ["all"],
        "list_selectors": {
            "container": ".list li, .news-list li, .bidding-list tr",
            "title": "a",
            "date": ".date, .time, span",
            "link": "a",
        },
        "detail_selectors": {
            "title": "h1, .title",
            "content": ".content, .article",
        },
        "encoding": "utf-8",
        "page_type": "spa",
        "spa_wait_selector": ".list, .news-list, .content",
        "spa_wait_timeout": 15000,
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
