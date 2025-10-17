import numpy as np
import boto3
from datetime import datetime, timedelta
from typing import Dict, Any, List
from botocore.exceptions import ClientError


async def forecast_cost(metric: str, service_name: str, horizon_hours: int = 24) -> Dict[str, Any]:
    """
    Forecast future metric values and potential costs using linear regression on historical CloudWatch data.
    
    Args:
        metric: Metric type to forecast (cpu, memory, requests, latency)
        service_name: App Runner service name
        horizon_hours: Hours to forecast into the future (default: 24)
        
    Returns:
        Dictionary with forecast data and cost estimates
        
    Raises:
        RuntimeError: If CloudWatch API fails or insufficient data
    """
    try:
        cw = boto3.client("cloudwatch")
        
        # Fetch historical data (last 7 days for better trend analysis)
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=7)
        
        # Map friendly names to CloudWatch metrics
        metric_map = {
            "cpu": "CPUUtilization",
            "memory": "MemoryUtilization",
            "requests": "RequestCount",
            "latency": "RequestLatency",
            "4xx": "Http4xxCount",
            "5xx": "Http5xxCount"
        }
        
        metric_name = metric_map.get(metric.lower(), metric)
        
        # Fetch historical data
        response = cw.get_metric_statistics(
            Namespace="AWS/AppRunner",
            MetricName=metric_name,
            Dimensions=[{"Name": "ServiceName", "Value": service_name}],
            StartTime=start_time,
            EndTime=end_time,
            Period=3600,  # 1-hour intervals
            Statistics=["Average"]
        )
        
        datapoints = response.get("Datapoints", [])
        
        if len(datapoints) < 24:
            raise RuntimeError(f"Insufficient historical data for forecasting. Need at least 24 hours, got {len(datapoints)} data points.")
        
        # Sort by timestamp
        datapoints.sort(key=lambda x: x["Timestamp"])
        
        # Extract values and create time series
        timestamps = np.arange(len(datapoints))
        values = np.array([dp.get("Average", 0) for dp in datapoints])
        
        # Perform linear regression
        coeffs = np.polyfit(timestamps, values, 1)  # Linear fit (degree 1)
        
        # Generate future predictions
        future_hours = int(horizon_hours)
        future_timestamps = np.arange(len(datapoints), len(datapoints) + future_hours)
        predicted_values = np.polyval(coeffs, future_timestamps)
        
        # Ensure predictions are non-negative
        predicted_values = np.maximum(predicted_values, 0)
        
        # Calculate statistics
        current_avg = float(np.mean(values[-24:]))  # Last 24 hours average
        predicted_avg = float(np.mean(predicted_values))
        trend = "increasing" if coeffs[0] > 0.1 else "decreasing" if coeffs[0] < -0.1 else "stable"
        
        # Estimate cost impact (simplified model)
        # App Runner charges per vCPU-hour and GB-hour
        # This is a rough estimate - actual costs depend on instance size
        cost_per_unit = {
            "CPUUtilization": 0.064,  # $/vCPU-hour (approximate)
            "MemoryUtilization": 0.007,  # $/GB-hour (approximate)
            "RequestCount": 0.0,  # No direct cost, but indicates traffic
            "RequestLatency": 0.0,  # Performance metric, no direct cost
            "Http4xxCount": 0.0,
            "Http5xxCount": 0.0
        }
        
        cost_multiplier = cost_per_unit.get(metric_name, 0.0)
        estimated_cost = float(predicted_avg * cost_multiplier * horizon_hours / 100)  # Rough estimate
        
        return {
            "forecast_start": end_time.isoformat(),
            "metric": metric_name,
            "service_name": service_name,
            "horizon_hours": horizon_hours,
            "historical_data_points": len(datapoints),
            "current_average": round(current_avg, 2),
            "predicted_average": round(predicted_avg, 2),
            "trend": trend,
            "trend_slope": round(float(coeffs[0]), 4),
            "predicted_values": [round(float(v), 2) for v in predicted_values],
            "estimated_cost_impact_usd": round(estimated_cost, 4),
            "cost_note": "Cost estimate is approximate. Actual costs depend on instance configuration."
        }
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        raise RuntimeError(f"AWS CloudWatch API error ({error_code}): {error_msg}")
    
    except Exception as e:
        raise RuntimeError(f"Forecast error: {str(e)}")
