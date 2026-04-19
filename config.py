"""
项目配置文件
"""
import os

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 数据库配置
DATABASE_PATH = os.path.join(BASE_DIR, 'alphacore.db')
SQLALCHEMY_DATABASE_URI = f'sqlite:///{DATABASE_PATH}'
SQLALCHEMY_TRACK_MODIFICATIONS = False

# 沿深300ETF配置
INDEX_CODE = "510300"  # 沿深300ETF华泰柏瑞
INDEX_NAME = "沿深300ETF"
IS_ETF = True  # 是否为ETF

# 定投配置
MONTHLY_BASE_AMOUNT = 20000  # 每月基础投入金额（元）
INVESTMENT_DAY = 1  # 每月定投日

# 策略参数
# 定期不定额策略估值区间
VALUATION_LOW = 12  # PE低于此值视为低估
VALUATION_HIGH = 18  # PE高于此值视为高估
VALUATION_MULTIPLIER_LOW = 1.5  # 低估时投入倍数
VALUATION_MULTIPLIER_HIGH = 0.5  # 高估时投入倍数

# 价值平均策略
TARGET_MONTHLY_GROWTH = 10000  # 目标每月市值增长

# 均线策略
MA_PERIOD = 250  # 250日均线
MA_DEVIATION_THRESHOLD = 0.2  # 偏离度阈值

# 回测配置
BACKTEST_START_DATE = "2015-01-01"  # 默认回测开始日期

# 定时任务配置
SCHEDULER_TIMEZONE = "Asia/Shanghai"
DATA_UPDATE_HOUR = 18  # 每日数据更新时间（收盘后）
DATA_UPDATE_MINUTE = 0
