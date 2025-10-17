import boto3
import datetime
from typing import Dict, List, Any, Optional
from botocore.exceptions import ClientError, BotoCoreError


async def fetch_cost_and_usage(service_name: Optional[str] = None, days: int = 7) -> Dict[str, Any]:
    """
    Fetch AWS cost and usage data from Cost Explorer.
    
    Args:
        service_name: Optional service name filter
        days: Number of days to look back (default: 7)
    
    Returns:
        Dictionary containing cost analysis
    
    Raises:
        RuntimeError: If Cost Explorer API call fails
    """
    try:
        ce_client = boto3.client("ce", region_name="us-east-1")  # Cost Explorer is in us-east-1
        
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        
        # Get cost by service
        response = ce_client.get_cost_and_usage(
            TimePeriod={
                'Start': start_date.strftime('%Y-%m-%d'),
                'End': end_date.strftime('%Y-%m-%d')
            },
            Granularity='DAILY',
            Metrics=['UnblendedCost'],
            GroupBy=[
                {
                    'Type': 'DIMENSION',
                    'Key': 'SERVICE'
                }
            ]
        )
        
        # Parse results
        results_by_time = response.get('ResultsByTime', [])
        
        # Aggregate costs by service
        service_costs = {}
        daily_totals = []
        
        for result in results_by_time:
            date = result['TimePeriod']['Start']
            groups = result.get('Groups', [])
            
            daily_total = 0
            for group in groups:
                service = group['Keys'][0]
                cost = float(group['Metrics']['UnblendedCost']['Amount'])
                
                if service not in service_costs:
                    service_costs[service] = {
                        'service': service,
                        'total_cost': 0,
                        'daily_costs': []
                    }
                
                service_costs[service]['total_cost'] += cost
                service_costs[service]['daily_costs'].append({
                    'date': date,
                    'cost': cost
                })
                daily_total += cost
            
            daily_totals.append({
                'date': date,
                'total_cost': daily_total
            })
        
        # Calculate total cost
        total_cost = sum(s['total_cost'] for s in service_costs.values())
        
        # Sort services by cost descending
        top_services = sorted(
            service_costs.values(),
            key=lambda x: x['total_cost'],
            reverse=True
        )[:10]  # Top 10 services
        
        # Calculate cost trends
        if len(daily_totals) >= 2:
            yesterday_cost = daily_totals[-1]['total_cost']
            day_before_cost = daily_totals[-2]['total_cost'] if len(daily_totals) > 1 else 0
            
            if day_before_cost > 0:
                daily_change_percent = ((yesterday_cost - day_before_cost) / day_before_cost) * 100
            else:
                daily_change_percent = 0
        else:
            daily_change_percent = 0
        
        # Calculate average daily cost
        avg_daily_cost = total_cost / days if days > 0 else 0
        
        # Forecast next 7 days (simple linear projection)
        forecast_7_days = avg_daily_cost * 7
        forecast_30_days = avg_daily_cost * 30
        
        return {
            'time_period': {
                'start': start_date.isoformat(),
                'end': end_date.isoformat(),
                'days': days
            },
            'total_cost': round(total_cost, 2),
            'avg_daily_cost': round(avg_daily_cost, 2),
            'daily_change_percent': round(daily_change_percent, 2),
            'forecast': {
                '7_days': round(forecast_7_days, 2),
                '30_days': round(forecast_30_days, 2)
            },
            'top_services': [
                {
                    'service': s['service'],
                    'cost': round(s['total_cost'], 2),
                    'percentage': round((s['total_cost'] / total_cost * 100), 2) if total_cost > 0 else 0
                }
                for s in top_services
            ],
            'daily_breakdown': daily_totals
        }
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        
        # Handle common permission errors
        if error_code == 'AccessDeniedException':
            return {
                'error': 'Cost Explorer access denied',
                'message': 'Add ce:GetCostAndUsage permission to your IAM policy',
                'total_cost': 0,
                'top_services': []
            }
        
        raise RuntimeError(f"Cost Explorer API error ({error_code}): {error_msg}")
    
    except Exception as e:
        raise RuntimeError(f"Unexpected error fetching cost data: {str(e)}")


async def fetch_budgets() -> Dict[str, Any]:
    """
    Fetch AWS Budget information and alerts.
    
    Returns:
        Dictionary containing budget information
    
    Raises:
        RuntimeError: If Budgets API call fails
    """
    try:
        budgets_client = boto3.client("budgets")
        
        # Get account ID
        sts_client = boto3.client("sts")
        account_id = sts_client.get_caller_identity()['Account']
        
        # List budgets
        response = budgets_client.describe_budgets(
            AccountId=account_id
        )
        
        budgets_list = response.get('Budgets', [])
        
        formatted_budgets = []
        for budget in budgets_list:
            budget_name = budget.get('BudgetName')
            budget_limit = float(budget.get('BudgetLimit', {}).get('Amount', 0))
            calculated_spend = budget.get('CalculatedSpend', {})
            actual_spend = float(calculated_spend.get('ActualSpend', {}).get('Amount', 0))
            forecasted_spend = float(calculated_spend.get('ForecastedSpend', {}).get('Amount', 0))
            
            # Calculate percentages
            if budget_limit > 0:
                actual_percent = (actual_spend / budget_limit) * 100
                forecasted_percent = (forecasted_spend / budget_limit) * 100
            else:
                actual_percent = 0
                forecasted_percent = 0
            
            # Determine status
            if actual_percent >= 100:
                status = 'EXCEEDED'
            elif actual_percent >= 80:
                status = 'WARNING'
            elif forecasted_percent >= 100:
                status = 'FORECAST_EXCEEDED'
            else:
                status = 'OK'
            
            formatted_budgets.append({
                'name': budget_name,
                'limit': round(budget_limit, 2),
                'actual_spend': round(actual_spend, 2),
                'forecasted_spend': round(forecasted_spend, 2),
                'actual_percent': round(actual_percent, 2),
                'forecasted_percent': round(forecasted_percent, 2),
                'status': status,
                'time_unit': budget.get('TimeUnit', 'MONTHLY')
            })
        
        return {
            'account_id': account_id,
            'budgets_count': len(formatted_budgets),
            'budgets': formatted_budgets,
            'has_alerts': any(b['status'] in ['EXCEEDED', 'WARNING', 'FORECAST_EXCEEDED'] for b in formatted_budgets)
        }
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        
        # Handle permission errors
        if error_code == 'AccessDeniedException':
            return {
                'error': 'Budgets access denied',
                'message': 'Add budgets:DescribeBudgets permission to your IAM policy',
                'budgets_count': 0,
                'budgets': [],
                'has_alerts': False
            }
        
        raise RuntimeError(f"Budgets API error ({error_code}): {error_msg}")
    
    except Exception as e:
        raise RuntimeError(f"Unexpected error fetching budgets: {str(e)}")


async def detect_cost_anomalies(days: int = 7) -> Dict[str, Any]:
    """
    Detect cost anomalies using AWS Cost Anomaly Detection.
    
    Args:
        days: Number of days to look back
    
    Returns:
        Dictionary containing detected anomalies
    """
    try:
        ce_client = boto3.client("ce", region_name="us-east-1")
        
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        
        # Get anomalies
        response = ce_client.get_anomalies(
            DateInterval={
                'StartDate': start_date.strftime('%Y-%m-%d'),
                'EndDate': end_date.strftime('%Y-%m-%d')
            },
            MaxResults=50
        )
        
        anomalies = response.get('Anomalies', [])
        
        formatted_anomalies = []
        for anomaly in anomalies:
            impact = anomaly.get('Impact', {})
            max_impact = float(impact.get('MaxImpact', 0))
            total_impact = float(impact.get('TotalImpact', 0))
            
            formatted_anomalies.append({
                'anomaly_id': anomaly.get('AnomalyId'),
                'anomaly_score': round(float(anomaly.get('AnomalyScore', {}).get('CurrentScore', 0)), 2),
                'max_impact': round(max_impact, 2),
                'total_impact': round(total_impact, 2),
                'start_date': anomaly.get('AnomalyStartDate'),
                'end_date': anomaly.get('AnomalyEndDate'),
                'dimension_value': anomaly.get('DimensionValue', 'Unknown'),
                'root_causes': anomaly.get('RootCauses', [])
            })
        
        return {
            'anomalies_count': len(formatted_anomalies),
            'anomalies': formatted_anomalies,
            'total_impact': round(sum(a['total_impact'] for a in formatted_anomalies), 2)
        }
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        
        if error_code == 'AccessDeniedException':
            return {
                'error': 'Cost Anomaly Detection access denied',
                'message': 'Add ce:GetAnomalies permission to your IAM policy',
                'anomalies_count': 0,
                'anomalies': [],
                'total_impact': 0
            }
        
        return {
            'anomalies_count': 0,
            'anomalies': [],
            'total_impact': 0,
            'error': f'Error: {error_code}'
        }
    
    except Exception as e:
        return {
            'anomalies_count': 0,
            'anomalies': [],
            'total_impact': 0,
            'error': str(e)
        }

