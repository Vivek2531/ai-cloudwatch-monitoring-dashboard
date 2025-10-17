import boto3
import datetime
from typing import Dict, List, Any, Optional
from botocore.exceptions import ClientError, BotoCoreError

_service_id_cache: Dict[str, Optional[str]] = {}
_cloudwatch_client = None
_apprunner_client = None

def _get_cloudwatch_client():
    global _cloudwatch_client
    if _cloudwatch_client is None:
        _cloudwatch_client = boto3.client("cloudwatch")
    return _cloudwatch_client

def _get_apprunner_client():
    global _apprunner_client
    if _apprunner_client is None:
        _apprunner_client = boto3.client("apprunner")
    return _apprunner_client


async def fetch_metric(metric_type: str, service_name: str, minutes: int = 60, period_seconds: int = 300) -> List[Dict[str, Any]]:
    try:
        cw = _get_cloudwatch_client()
        end = datetime.datetime.utcnow()
        start = end - datetime.timedelta(minutes=minutes)
        
        if minutes <= 5:
            period_seconds = 60
        elif minutes <= 30:
            period_seconds = 60
        elif minutes <= 360:
            period_seconds = 300
        else:
            period_seconds = 3600

        metric_map = {
            "cpu": "CPUUtilization",
            "cpuutilization": "CPUUtilization",
            "memory": "MemoryUtilization",
            "memoryutilization": "MemoryUtilization",
            "requests": "Requests",
            "requestcount": "Requests",
            "latency": "RequestLatency",
            "requestlatency": "RequestLatency",
            "2xx": "2xxStatusResponses",
            "2xxstatusresponses": "2xxStatusResponses",
            "4xx": "4xxStatusResponses",
            "4xxstatusresponses": "4xxStatusResponses",
            "http4xxcount": "4xxStatusResponses",
            "5xx": "5xxStatusResponses",
            "5xxstatusresponses": "5xxStatusResponses",
            "http5xxcount": "5xxStatusResponses",
            "activeinstances": "ActiveInstances",
            "concurrency": "Concurrency"
        }

        metric_name = metric_map.get(metric_type.lower())
        if not metric_name:
            raise ValueError(f"Invalid metric type: {metric_type}. Valid types: {list(set(metric_map.values()))}")

        service_id = _service_id_cache.get(service_name)
        
        if service_id is None and service_name not in _service_id_cache:
            try:
                apprunner = _get_apprunner_client()
                services_response = apprunner.list_services()
                for service in services_response.get('ServiceSummaryList', []):
                    if service['ServiceName'] == service_name:
                        service_id = service['ServiceId']
                        _service_id_cache[service_name] = service_id
                        break
                
                if service_id is None:
                    _service_id_cache[service_name] = None
            except Exception:
                _service_id_cache[service_name] = None
        
        dimensions = [{"Name": "ServiceName", "Value": service_name}]
        if service_id:
            dimensions.append({"Name": "ServiceID", "Value": service_id})

        res = cw.get_metric_statistics(
            Namespace="AWS/AppRunner",
            MetricName=metric_name,
            Dimensions=dimensions,
            StartTime=start,
            EndTime=end,
            Period=period_seconds,
            Statistics=["Average", "Maximum", "Minimum", "Sum"]
        )
        
        datapoints = res.get("Datapoints", [])
        datapoints.sort(key=lambda x: x.get("Timestamp", datetime.datetime.min))
        
        return datapoints
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        raise RuntimeError(f"AWS CloudWatch API error ({error_code}): {error_msg}")
    
    except BotoCoreError as e:
        raise RuntimeError(f"AWS connection error: {str(e)}")
    
    except Exception as e:
        raise RuntimeError(f"Unexpected error fetching metrics: {str(e)}")
