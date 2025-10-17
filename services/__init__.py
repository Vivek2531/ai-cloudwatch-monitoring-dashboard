"""
Services package for AI-powered CloudWatch Metrics API.

This package provides:
- cloudwatch_service: Fetch metrics from AWS CloudWatch
- llm_service: AI analysis using AWS Bedrock Claude
- forecast_service: Predict future metric trends and costs
"""

from .cloudwatch_service import fetch_metric
from .llm_service import summarize_metrics, load_config
from .forecast_service import forecast_cost

__all__ = [
    "fetch_metric",
    "summarize_metrics",
    "load_config",
    "forecast_cost"
]

