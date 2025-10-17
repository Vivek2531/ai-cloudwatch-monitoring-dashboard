import os
import asyncio
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from services.cloudwatch_service import fetch_metric
from services.llm_service import summarize_metrics, load_config
from services.forecast_service import forecast_cost
from services.logs_service import fetch_recent_logs
from services.cost_service import fetch_cost_and_usage, fetch_budgets, detect_cost_anomalies
from services.anomaly_service import analyze_all_metrics_for_anomalies

APP_RUNNER_SERVICE_NAME = os.getenv("APP_RUNNER_SERVICE_NAME")

if APP_RUNNER_SERVICE_NAME:
    print(f"Configured service: {APP_RUNNER_SERVICE_NAME}")
else:
    print("Warning: APP_RUNNER_SERVICE_NAME not set")

app = FastAPI(
    title="AWS Bedrock AI Metrics API",
    description="AI-powered CloudWatch metrics analysis for AWS App Runner services",
    version="1.0.0"
)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


@app.on_event("startup")
async def startup_event():
    print("=" * 60)
    print("AI Metrics API Starting...")
    print(f"AWS Region: {os.getenv('AWS_REGION', 'Not set')}")
    print(f"Service Name: {APP_RUNNER_SERVICE_NAME or 'Not configured'}")
    print(f"Bedrock Model: {os.getenv('BEDROCK_MODEL_ID', 'Not set')}")
    print("=" * 60)


@app.exception_handler(ValueError)
async def value_error_handler(request, exc):
    return JSONResponse(
        status_code=400,
        content={"error": "Validation Error", "detail": str(exc)}
    )


@app.exception_handler(RuntimeError)
async def runtime_error_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"error": "Runtime Error", "detail": str(exc)}
    )


@app.get("/", response_class=HTMLResponse)
async def root():
    dashboard_path = TEMPLATES_DIR / "dashboard.html"
    if dashboard_path.exists():
        with open(dashboard_path, "r") as f:
            return HTMLResponse(content=f.read())
    else:
        return HTMLResponse(content="""
            <h1>Dashboard not found</h1>
            <p>Please ensure templates/dashboard.html exists.</p>
            <p><a href="/docs">View API Documentation</a></p>
        """, status_code=404)


@app.get("/health")
async def health():
    return {
        "status": "OK",
        "service": "AI Metrics API",
        "configured_service": APP_RUNNER_SERVICE_NAME or "Not configured"
    }


@app.get("/metrics/{metric_type}")
async def get_metric(
    metric_type: str,
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    minutes: int = Query(default=60, ge=1, le=10080, description="Time range in minutes (max 7 days)"),
    period_seconds: int = Query(default=300, ge=60, le=3600, description="Data point period in seconds")
):
    """
    Fetch a specific CloudWatch metric for the App Runner service.
    
    - **metric_type**: cpu, memory, requests, latency, 4xx, or 5xx
    - **service_name**: App Runner service name (optional if configured)
    - **minutes**: Time range (1-10080 minutes / 7 days)
    - **period_seconds**: Granularity (60-3600 seconds)
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(
            status_code=400,
            detail="service_name is required. Provide it as a query parameter or set APP_RUNNER_SERVICE_NAME in environment."
        )
    
    try:
        data = await fetch_metric(metric_type, svc_name, minutes, period_seconds)
        return {
            "metric_type": metric_type,
            "service_name": svc_name,
            "time_range_minutes": minutes,
            "data_points": len(data),
            "data": data
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/summary")
async def get_summary(
    metric: str,
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    minutes: int = Query(default=1440, ge=1, le=10080, description="Time range in minutes")
):
    """
    Generate an AI summary for a specific metric using AWS Bedrock Claude Sonnet 4.5.
    
    - **metric**: cpu, memory, requests, latency, 4xx, or 5xx
    - **service_name**: App Runner service name (optional if configured)
    - **minutes**: Time range (1-10080 minutes / 7 days)
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(
            status_code=400,
            detail="service_name is required. Provide it as a query parameter or set APP_RUNNER_SERVICE_NAME in environment."
        )
    
    try:
        data = await fetch_metric(metric, svc_name, minutes)
        
        if not data:
            return {
                "metric": metric,
                "service_name": svc_name,
                "summary": "No data available for the specified time range.",
                "data_points": 0
            }
        
        summary = await summarize_metrics(metric, data)
        return {
            "metric": metric,
            "service_name": svc_name,
            "time_range_minutes": minutes,
            "data_points": len(data),
            "summary": summary
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/forecast/cost")
async def get_forecast(
    metric: str,
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    horizon_hours: int = Query(default=24, ge=1, le=168, description="Forecast horizon in hours (max 7 days)")
):
    """
    Forecast potential costs for the given metric.
    
    - **metric**: Metric to forecast (cpu, memory, requests, latency)
    - **service_name**: App Runner service name (optional if configured)
    - **horizon_hours**: Hours to forecast (1-168 hours / 7 days)
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(
            status_code=400,
            detail="service_name is required. Provide it as a query parameter or set APP_RUNNER_SERVICE_NAME in environment."
        )
    
    try:
        forecast = await forecast_cost(metric, svc_name, horizon_hours)
        return forecast
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Forecast error: {str(e)}")

# 🆕 Unified Dashboard Endpoint
@app.get("/dashboard")
async def get_dashboard(
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    minutes: int = Query(default=60, ge=1, le=10080, description="Time range in minutes")
):
    """
    Fetch all App Runner metrics and generate a single AI summary using AWS Bedrock Claude Sonnet 4.5.
    
    This endpoint fetches all 6 metrics in parallel for maximum performance:
    - CPU Utilization
    - Memory Utilization
    - Request Count
    - Request Latency
    - HTTP 4xx Errors
    - HTTP 5xx Errors
    
    The AI analyzes all metrics together to provide comprehensive insights.
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(
            status_code=400,
            detail="service_name is required. Provide it as a query parameter or set APP_RUNNER_SERVICE_NAME in environment."
        )
    
    try:
        # Run all metric fetches in parallel (including new metrics)
        cpu, mem, req, lat, resp2xx, err4, err5, instances, concurrency = await asyncio.gather(
            fetch_metric("CPUUtilization", svc_name, minutes),
            fetch_metric("MemoryUtilization", svc_name, minutes),
            fetch_metric("Requests", svc_name, minutes),
            fetch_metric("RequestLatency", svc_name, minutes),
            fetch_metric("2xxStatusResponses", svc_name, minutes),
            fetch_metric("4xxStatusResponses", svc_name, minutes),
            fetch_metric("5xxStatusResponses", svc_name, minutes),
            fetch_metric("ActiveInstances", svc_name, minutes),
            fetch_metric("Concurrency", svc_name, minutes),
            return_exceptions=True  # Don't fail everything if one metric fails
        )
        
        # Handle any errors in parallel fetches
        errors = {}
        if isinstance(cpu, Exception):
            errors["cpu"] = str(cpu)
            cpu = []
        if isinstance(mem, Exception):
            errors["memory"] = str(mem)
            mem = []
        if isinstance(req, Exception):
            errors["requests"] = str(req)
            req = []
        if isinstance(lat, Exception):
            errors["latency"] = str(lat)
            lat = []
        if isinstance(resp2xx, Exception):
            errors["2xx"] = str(resp2xx)
            resp2xx = []
        if isinstance(err4, Exception):
            errors["4xx"] = str(err4)
            err4 = []
        if isinstance(err5, Exception):
            errors["5xx"] = str(err5)
            err5 = []
        if isinstance(instances, Exception):
            errors["instances"] = str(instances)
            instances = []
        if isinstance(concurrency, Exception):
            errors["concurrency"] = str(concurrency)
            concurrency = []

        metrics = {
            "cpu_utilization": cpu,
            "memory_utilization": mem,
            "request_count": req,
            "latency": lat,
            "http_2xx": resp2xx,
            "http_4xx": err4,
            "http_5xx": err5,
            "active_instances": instances,
            "concurrency": concurrency
        }
        
        # Fetch logs to help AI analyze error root causes
        try:
            log_group = f"/aws/apprunner/{svc_name}"
            logs_data = await fetch_recent_logs(log_group, minutes=minutes, limit=50)
            metrics["logs"] = logs_data
        except Exception as log_error:
            # Log fetch failed, continue without logs
            errors["logs"] = f"Could not fetch logs: {str(log_error)}"

        summary = await summarize_metrics("overall", metrics, minutes)

        response = {
            "service_name": svc_name,
            "period_minutes": minutes,
            "metrics": metrics,
            "ai_summary": summary,
            "timestamp": asyncio.get_event_loop().time()
        }
        
        if errors:
            response["warnings"] = errors

        return response
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Dashboard error: {str(e)}")


# 🆕 Comprehensive Dashboard with Logs, Cost, and Anomalies
@app.get("/dashboard/comprehensive")
async def get_comprehensive_dashboard(
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    minutes: int = Query(default=60, ge=1, le=10080, description="Time range in minutes"),
    log_group: Optional[str] = Query(default=None, description="CloudWatch Log Group name"),
    include_costs: bool = Query(default=True, description="Include cost analysis"),
    include_logs: bool = Query(default=True, description="Include log analysis")
):
    """
    Comprehensive monitoring dashboard with metrics, logs, costs, budgets, and anomaly detection.
    
    Features:
    - All 6 CloudWatch metrics
    - Log analysis with error detection
    - Cost and usage tracking
    - Budget status and alerts
    - Cost anomaly detection
    - Metric anomaly detection (spikes/drops)
    - AI-powered comprehensive analysis
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(
            status_code=400,
            detail="service_name is required"
        )
    
    try:
        # Prepare tasks list
        tasks = []
        task_names = []
        
        # Always fetch metrics
        tasks.extend([
            fetch_metric("CPUUtilization", svc_name, minutes),
            fetch_metric("MemoryUtilization", svc_name, minutes),
            fetch_metric("Requests", svc_name, minutes),  # Fixed: Use correct metric name
            fetch_metric("RequestLatency", svc_name, minutes),
            fetch_metric("4xxStatusResponses", svc_name, minutes),  # Fixed: Use correct metric name
            fetch_metric("5xxStatusResponses", svc_name, minutes)  # Fixed: Use correct metric name
        ])
        task_names.extend(['cpu', 'memory', 'requests', 'latency', '4xx', '5xx'])
        
        # Add logs if requested
        if include_logs and log_group:
            tasks.append(fetch_recent_logs(log_group, minutes))
            task_names.append('logs')
        
        # Add cost data if requested
        if include_costs:
            cost_days = min(7, minutes // 1440) if minutes >= 1440 else 7  # Convert minutes to days
            tasks.extend([
                fetch_cost_and_usage(svc_name, cost_days),
                fetch_budgets(),
                detect_cost_anomalies(cost_days)
            ])
            task_names.extend(['costs', 'budgets', 'cost_anomalies'])
        
        # Run all tasks in parallel
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Parse results
        data = {}
        errors = {}
        
        for i, (name, result) in enumerate(zip(task_names, results)):
            if isinstance(result, Exception):
                errors[name] = str(result)
                data[name] = [] if name in ['cpu', 'memory', 'requests', 'latency', '4xx', '5xx'] else {}
            else:
                data[name] = result
        
        # Organize metrics
        metrics = {
            "cpu_utilization": data.get('cpu', []),
            "memory_utilization": data.get('memory', []),
            "request_count": data.get('requests', []),
            "latency": data.get('latency', []),
            "http_4xx": data.get('4xx', []),
            "http_5xx": data.get('5xx', []),
        }
        
        # Detect anomalies in metrics
        anomaly_analysis = analyze_all_metrics_for_anomalies(metrics)
        
        # Prepare comprehensive data for AI
        ai_input = {
            "service_name": svc_name,
            "time_range_minutes": minutes,
            "metrics": metrics,
            "anomalies": anomaly_analysis,
        }
        
        if include_logs and log_group:
            ai_input["logs"] = data.get('logs', {})
        
        if include_costs:
            ai_input["costs"] = data.get('costs', {})
            ai_input["budgets"] = data.get('budgets', {})
            ai_input["cost_anomalies"] = data.get('cost_anomalies', {})
        
        # Generate comprehensive AI analysis
        ai_summary = await summarize_metrics("overall", metrics, minutes)
        
        response = {
            "service_name": svc_name,
            "period_minutes": minutes,
            "timestamp": asyncio.get_event_loop().time(),
            "metrics": metrics,
            "anomaly_detection": anomaly_analysis,
            "ai_analysis": ai_summary,
        }
        
        if include_logs and log_group:
            response["logs"] = data.get('logs', {})
        
        if include_costs:
            response["costs"] = data.get('costs', {})
            response["budgets"] = data.get('budgets', {})
            response["cost_anomalies"] = data.get('cost_anomalies', {})
        
        if errors:
            response["warnings"] = errors
        
        return response
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Comprehensive dashboard error: {str(e)}")


# Logs Endpoint
@app.get("/logs")
async def get_logs(
    log_group: str = Query(..., description="CloudWatch Log Group name"),
    minutes: int = Query(default=60, ge=1, le=10080, description="Time range in minutes"),
    limit: int = Query(default=100, ge=1, le=1000, description="Maximum log entries")
):
    """
    Fetch and analyze CloudWatch Logs.
    
    Returns:
    - Recent log entries
    - Error/warning counts
    - Error patterns
    - Log analysis
    """
    try:
        logs_data = await fetch_recent_logs(log_group, minutes, limit)
        return logs_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Logs error: {str(e)}")


# Cost and Usage Endpoint
@app.get("/costs")
async def get_costs(
    days: int = Query(default=7, ge=1, le=90, description="Number of days to analyze")
):
    """
    Fetch AWS cost and usage data.
    
    Returns:
    - Total cost for period
    - Cost breakdown by service
    - Daily cost trends
    - Cost forecast
    """
    try:
        cost_data = await fetch_cost_and_usage(days=days)
        return cost_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cost data error: {str(e)}")


# Budgets Endpoint
@app.get("/budgets")
async def get_budgets_info():
    """
    Fetch AWS Budget information and alerts.
    
    Returns:
    - All configured budgets
    - Budget vs actual spend
    - Forecasted spend
    - Budget alerts
    """
    try:
        budgets_data = await fetch_budgets()
        return budgets_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Budgets error: {str(e)}")


# 🚨 Cost Anomalies Endpoint
@app.get("/costs/anomalies")
async def get_cost_anomalies(
    days: int = Query(default=7, ge=1, le=90, description="Number of days to analyze")
):
    """
    Detect cost anomalies using AWS Cost Anomaly Detection.
    
    Returns:
    - Detected cost anomalies
    - Anomaly scores
    - Financial impact
    - Root causes
    """
    try:
        anomalies_data = await detect_cost_anomalies(days)
        return anomalies_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cost anomalies error: {str(e)}")


# Metric Anomalies Endpoint
@app.get("/anomalies")
async def get_metric_anomalies(
    service_name: Optional[str] = Query(default=None, description="App Runner service name"),
    minutes: int = Query(default=60, ge=1, le=10080, description="Time range in minutes")
):
    """
    Detect anomalies in CloudWatch metrics (spikes, drops, sudden changes).
    
    Returns:
    - Anomaly detection for all metrics
    - Statistical analysis
    - Spike/drop detection
    - Trend analysis
    """
    svc_name = service_name or APP_RUNNER_SERVICE_NAME
    if not svc_name:
        raise HTTPException(status_code=400, detail="service_name is required")
    
    try:
        # Fetch all metrics
        cpu, mem, req, lat, err4, err5 = await asyncio.gather(
            fetch_metric("CPUUtilization", svc_name, minutes),
            fetch_metric("MemoryUtilization", svc_name, minutes),
            fetch_metric("Requests", svc_name, minutes),  # Fixed: Use correct metric name
            fetch_metric("RequestLatency", svc_name, minutes),
            fetch_metric("4xxStatusResponses", svc_name, minutes),  # Fixed: Use correct metric name
            fetch_metric("5xxStatusResponses", svc_name, minutes),  # Fixed: Use correct metric name
            return_exceptions=True
        )
        
        metrics = {
            "cpu_utilization": cpu if not isinstance(cpu, Exception) else [],
            "memory_utilization": mem if not isinstance(mem, Exception) else [],
            "request_count": req if not isinstance(req, Exception) else [],
            "latency": lat if not isinstance(lat, Exception) else [],
            "http_4xx": err4 if not isinstance(err4, Exception) else [],
            "http_5xx": err5 if not isinstance(err5, Exception) else [],
        }
        
        # Analyze for anomalies
        anomaly_analysis = analyze_all_metrics_for_anomalies(metrics)
        
        return {
            "service_name": svc_name,
            "period_minutes": minutes,
            "anomaly_analysis": anomaly_analysis
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Anomaly detection error: {str(e)}")
