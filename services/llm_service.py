import os
import json
import time
import boto3
from typing import Dict, Any, List, Union
from botocore.exceptions import ClientError, BotoCoreError


def load_config() -> Dict[str, Any]:
    return {
        "LLM_PROVIDER": "bedrock",
        "AWS_REGION": os.getenv("AWS_REGION", "us-east-1"),
        "BEDROCK_MODEL_ID": os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-3-5-sonnet-20241022-v2:0"),
    }


async def summarize_metrics(metric_name: str, metric_data: Union[List[Dict], Dict], time_period: int = 60) -> str:
    try:
        cfg = load_config()
        bedrock = boto3.client("bedrock-runtime", region_name=cfg["AWS_REGION"])

        if metric_name == "overall":
            has_data = any(
                len(metric_data.get(key, [])) > 0 
                for key in ['cpu_utilization', 'memory_utilization', 'latency', 'request_count', 'http_4xx', 'http_5xx']
            )
            
            if not has_data:
                prompt = f"""You are an expert cloud monitoring specialist. The AWS App Runner metrics data is EMPTY.

Metrics Data:
{json.dumps(metric_data, indent=2, default=str)}

Provide ONLY this format:

**Overall Health:**
NO DATA AVAILABLE

**Summary:**
1. No metrics data available for the selected time period.
2. This could indicate the service just started, low traffic, or a monitoring configuration issue.

**Errors:**
1. No error metrics available to analyze.

**Recommendations:**
1. Verify the service is running and receiving traffic by checking AWS App Runner console.
2. Confirm the time range selection - try a longer period (30 minutes or 1 hour) to capture data.
3. If service is active, check CloudWatch metric collection is properly configured.

**Action Items:**
1. Check AWS App Runner service status in the console to verify it's deployed and running.
2. Try selecting a longer time range (30 min, 1 hour) in the dashboard dropdown.
3. Send test traffic to the service URL to generate metrics data."""
            
            else:
                cpu_data = metric_data.get('cpu_utilization', [])
                memory_data = metric_data.get('memory_utilization', [])
                latency_data = metric_data.get('latency', [])
                request_data = metric_data.get('request_count', [])
                resp_2xx = metric_data.get('http_2xx', [])
                error_4xx = metric_data.get('http_4xx', [])
                error_5xx = metric_data.get('http_5xx', [])
                instances_data = metric_data.get('active_instances', [])
                concurrency_data = metric_data.get('concurrency', [])
                
                cpu_avg = sum([d.get('Average', 0) for d in cpu_data]) / len(cpu_data) if cpu_data else 0
                memory_avg = sum([d.get('Average', 0) for d in memory_data]) / len(memory_data) if memory_data else 0
                latency_avg = sum([d.get('Average', 0) for d in latency_data]) / len(latency_data) if latency_data else 0
                request_sum = sum([d.get('Sum', 0) for d in request_data])
                resp_2xx_sum = sum([d.get('Sum', 0) for d in resp_2xx])
                error_4xx_sum = sum([d.get('Sum', 0) for d in error_4xx])
                error_5xx_sum = sum([d.get('Sum', 0) for d in error_5xx])
                instances_avg = sum([d.get('Average', 0) for d in instances_data]) / len(instances_data) if instances_data else 1
                concurrency_avg = sum([d.get('Average', 0) for d in concurrency_data]) / len(concurrency_data) if concurrency_data else 0
                
                total_responses = resp_2xx_sum + error_4xx_sum + error_5xx_sum
                success_rate = (resp_2xx_sum / total_responses * 100) if total_responses > 0 else 100
                
                # Check if logs are included in the data
                has_logs = 'logs' in metric_data and metric_data.get('logs')
                
                log_context = ""
                if has_logs:
                    logs = metric_data.get('logs', {})
                    recent_logs = logs.get('logs', [])[:10]  # Last 10 log entries
                    log_context = f"""

RECENT APPLICATION LOGS (Last {len(recent_logs)} entries):
{chr(10).join([f"- [{log.get('timestamp', 'N/A')}] {log.get('message', 'N/A')}" for log in recent_logs]) if recent_logs else "No recent logs available"}

ERROR PATTERNS IN LOGS:
{logs.get('error_summary', 'No error analysis available')}
"""
                
                prompt = f"""You are a senior cloud monitoring specialist. Analyze the AWS App Runner service metrics and logs to provide ACCURATE, ACTIONABLE recommendations with ROOT CAUSE analysis.

CURRENT METRICS (Last {time_period} minutes):
- CPU Usage: {cpu_avg:.2f}%
- Memory Usage: {memory_avg:.2f}%
- Latency: {latency_avg:.2f}ms
- Total Requests: {request_sum:.0f}
- Success Rate: {success_rate:.1f}%
- 2xx Responses: {resp_2xx_sum:.0f}
- 4xx Errors: {error_4xx_sum:.0f}
- 5xx Errors: {error_5xx_sum:.0f}
- Active Instances: {instances_avg:.1f}
- Avg Concurrency: {concurrency_avg:.1f}

BASELINE STANDARDS:
CPU: <5% (low load), 5-20% (normal), 20-50% (busy), >50% (high)
Memory: <10% (low), 10-30% (normal), 30-60% (elevated), >60% (high)
Latency: <100ms (excellent), 100-500ms (acceptable), >500ms (slow)
Errors: 4xx >5% (client issues), 5xx >1% (critical server issues)
{log_context}
DETAILED RAW DATA:
{json.dumps(metric_data, indent=2, default=str)}

Provide analysis in EXACTLY this format:

**Overall Health:**
[HEALTHY/WARNING/CRITICAL] - One clear sentence about current service health.

**Summary:**
1. CPU and Memory utilization levels compared to baseline standards.
2. Request volume and success rate analysis.
3. Error rate assessment (4xx client errors, 5xx server errors).
4. Instance scaling and concurrency behavior.

**Errors:**
[If 4xx or 5xx errors exist: 
 - Identify the ROOT CAUSE from application logs if available
 - Specify which endpoints/routes are failing
 - Identify specific HTTP error codes (400, 401, 403, 404, 429, etc.)
 - Explain WHY these errors are occurring based on log evidence
 - If no logs available, provide likely causes based on error patterns]
[If no errors: State "No errors detected - service is operating normally"]

**Recommendations:**
[ONLY provide if metrics show issues or optimization opportunities]
[Each recommendation must be specific, actionable, and based on the actual metrics]
1. [First priority action with specific steps]
2. [Second priority action if needed]
3. [Third action if applicable]

**Action Items:**
[Specific tasks that should be completed, prioritized by urgency]
1. [Most urgent action with timeline]
2. [Next priority action]
3. [Additional action if needed]

CRITICAL RULES:
- Base ALL recommendations on the ACTUAL metrics provided
- If metrics are healthy (CPU <20%, Memory <30%, Latency <100ms, Errors <1%), say "Service is healthy - no immediate actions needed"
- Do NOT suggest cost reductions or instance downsizing unless CPU is consistently <5% AND Memory <10%
- Do NOT suggest auto-scaling changes unless there's evidence of scaling issues
- Be ACCURATE - do not invent problems that don't exist
- Keep recommendations realistic and actionable"""
        else:
            prompt = f"""You are an AI monitoring assistant analyzing AWS App Runner metrics.

Metric name: {metric_name}

Data:
{json.dumps(metric_data, indent=2, default=str)}

Please analyze this metric and provide:
1. **Summary** - What's the behavior over this time period?
2. **Trends** - Any concerning patterns or anomalies?
3. **Recommendations** - Should the team take any action?
4. **Health Status** - Is this metric within healthy ranges?

Keep your response concise and actionable."""

        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 600,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}]
        })

        max_retries = 3
        base_delay = 2
        
        for attempt in range(max_retries):
            try:
                response = bedrock.invoke_model(
                    modelId=cfg["BEDROCK_MODEL_ID"],
                    body=body,
                    accept="application/json",
                    contentType="application/json"
                )
                
                result = json.loads(response["body"].read().decode())
                return result["content"][0]["text"]
                
            except ClientError as e:
                error_code = e.response.get('Error', {}).get('Code', 'Unknown')
                
                if error_code == 'ThrottlingException' and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    print(f"Throttled by Bedrock. Retrying in {delay} seconds... (attempt {attempt + 1}/{max_retries})")
                    time.sleep(delay)
                    continue
                else:
                    raise
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        raise RuntimeError(f"AWS Bedrock API error ({error_code}): {error_msg}")
    
    except BotoCoreError as e:
        raise RuntimeError(f"AWS connection error: {str(e)}")
    
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Failed to parse Bedrock response: {str(e)}")
    
    except Exception as e:
        raise RuntimeError(f"Unexpected error in AI analysis: {str(e)}")
