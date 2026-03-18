"""
定时更新任务
"""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from data.fetcher import IndexDataFetcher
import config
import logging

# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 全局调度器
scheduler = None


def update_index_data():
    """更新指数数据的定时任务"""
    try:
        logger.info("开始执行定时数据更新任务...")
        fetcher = IndexDataFetcher(config.INDEX_CODE)
        result = fetcher.update_data()
        
        if result['success']:
            logger.info(f"数据更新成功: {result['message']}")
        else:
            logger.error(f"数据更新失败: {result['message']}")
    
    except Exception as e:
        logger.error(f"定时任务执行异常: {e}")


def start_scheduler():
    """启动定时任务调度器"""
    global scheduler
    
    if scheduler is not None and scheduler.running:
        logger.info("调度器已在运行")
        return
    
    scheduler = BackgroundScheduler(timezone=config.SCHEDULER_TIMEZONE)
    
    # 添加每日数据更新任务（收盘后）
    scheduler.add_job(
        update_index_data,
        trigger=CronTrigger(
            hour=config.DATA_UPDATE_HOUR,
            minute=config.DATA_UPDATE_MINUTE
        ),
        id='daily_data_update',
        name='每日数据更新',
        replace_existing=True
    )
    
    scheduler.start()
    logger.info(f"定时任务调度器已启动，每日 {config.DATA_UPDATE_HOUR}:{config.DATA_UPDATE_MINUTE:02d} 执行数据更新")


def stop_scheduler():
    """停止定时任务调度器"""
    global scheduler
    
    if scheduler is not None and scheduler.running:
        scheduler.shutdown()
        logger.info("定时任务调度器已停止")


def run_once():
    """立即执行一次数据更新"""
    update_index_data()


if __name__ == '__main__':
    # 测试：立即执行一次更新
    run_once()
