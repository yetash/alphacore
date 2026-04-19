"""
数据库模型定义
"""
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()


class IndexData(db.Model):
    """指数历史数据表"""
    __tablename__ = 'index_data'
    
    id = db.Column(db.Integer, primary_key=True)
    index_code = db.Column(db.String(10), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    open_price = db.Column(db.Float)
    high_price = db.Column(db.Float)
    low_price = db.Column(db.Float)
    close_price = db.Column(db.Float, nullable=False)
    volume = db.Column(db.BigInteger)
    amount = db.Column(db.Float)
    pe_ttm = db.Column(db.Float)  # 滚动市盈率
    pb = db.Column(db.Float)  # 市净率
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    __table_args__ = (
        db.UniqueConstraint('index_code', 'date', name='uix_index_date'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'index_code': self.index_code,
            'date': self.date.strftime('%Y-%m-%d'),
            'open_price': self.open_price,
            'high_price': self.high_price,
            'low_price': self.low_price,
            'close_price': self.close_price,
            'volume': self.volume,
            'amount': self.amount,
            'pe_ttm': self.pe_ttm,
            'pb': self.pb
        }


class InvestmentRecord(db.Model):
    """投资记录表"""
    __tablename__ = 'investment_records'
    
    id = db.Column(db.Integer, primary_key=True)
    strategy_name = db.Column(db.String(50), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False)
    index_code = db.Column(db.String(10), nullable=False)
    index_price = db.Column(db.Float, nullable=False)
    investment_amount = db.Column(db.Float, nullable=False)  # 投入金额
    shares_bought = db.Column(db.Float, nullable=False)  # 购买份额
    total_shares = db.Column(db.Float, nullable=False)  # 累计份额
    total_cost = db.Column(db.Float, nullable=False)  # 累计成本
    market_value = db.Column(db.Float, nullable=False)  # 当前市值
    profit_loss = db.Column(db.Float, nullable=False)  # 盈亏金额
    return_rate = db.Column(db.Float, nullable=False)  # 收益率
    pe_ttm = db.Column(db.Float)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    __table_args__ = (
        db.UniqueConstraint('strategy_name', 'date', name='uix_strategy_date'),
    )


class StrategyResult(db.Model):
    """策略回测结果表"""
    __tablename__ = 'strategy_results'
    
    id = db.Column(db.Integer, primary_key=True)
    strategy_name = db.Column(db.String(50), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    total_investment = db.Column(db.Float, nullable=False)  # 总投入
    final_value = db.Column(db.Float, nullable=False)  # 最终市值
    total_return = db.Column(db.Float, nullable=False)  # 总收益
    return_rate = db.Column(db.Float, nullable=False)  # 总收益率
    annualized_return = db.Column(db.Float, nullable=False)  # 年化收益率
    max_drawdown = db.Column(db.Float)  # 最大回撤
    sharpe_ratio = db.Column(db.Float)  # 夏普比率
    investment_count = db.Column(db.Integer)  # 投资次数
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'strategy_name': self.strategy_name,
            'start_date': self.start_date.strftime('%Y-%m-%d'),
            'end_date': self.end_date.strftime('%Y-%m-%d'),
            'total_investment': self.total_investment,
            'final_value': self.final_value,
            'total_return': self.total_return,
            'return_rate': self.return_rate,
            'annualized_return': self.annualized_return,
            'max_drawdown': self.max_drawdown,
            'sharpe_ratio': self.sharpe_ratio,
            'investment_count': self.investment_count
        }


class DataUpdateLog(db.Model):
    """数据更新日志表"""
    __tablename__ = 'data_update_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    index_code = db.Column(db.String(10), nullable=False)
    update_date = db.Column(db.Date, nullable=False)
    records_count = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='success')  # success/failed
    message = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)


class TradeRecord(db.Model):
    """用户实际买入记录表"""
    __tablename__ = 'trade_records'
    
    id = db.Column(db.Integer, primary_key=True)
    trade_date = db.Column(db.Date, nullable=False)  # 买入日期
    index_code = db.Column(db.String(10), nullable=False, default='000300')
    buy_price = db.Column(db.Float, nullable=False)  # 买入价格
    amount = db.Column(db.Float, nullable=False)  # 买入金额
    shares = db.Column(db.Float, nullable=False)  # 买入份额
    note = db.Column(db.String(200))  # 备注
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'trade_date': self.trade_date.strftime('%Y-%m-%d'),
            'index_code': self.index_code,
            'buy_price': self.buy_price,
            'amount': self.amount,
            'shares': self.shares,
            'note': self.note,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None
        }
