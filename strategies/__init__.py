"""
策略模块
"""
from .base import BaseStrategy
from .fixed_amount import FixedAmountStrategy
from .value_averaging import ValueAveragingStrategy
from .ma_strategy import MAStrategy

__all__ = ['BaseStrategy', 'FixedAmountStrategy', 'ValueAveragingStrategy', 'MAStrategy']
