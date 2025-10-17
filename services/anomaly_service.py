import statistics
from typing import Dict, List, Any, Optional
from datetime import datetime


def detect_metric_anomalies(metric_data: List[Dict[str, Any]], metric_name: str) -> Dict[str, Any]:
    """
    Detect anomalies in metric data using statistical analysis.
    
    Args:
        metric_data: List of metric data points from CloudWatch
        metric_name: Name of the metric being analyzed
    
    Returns:
        Dictionary containing anomaly analysis
    """
    if not metric_data or len(metric_data) < 3:
        return {
            'metric': metric_name,
            'has_anomalies': False,
            'anomalies': [],
            'message': 'Insufficient data for anomaly detection (need at least 3 data points)'
        }
    
    try:
        # Extract values
        values = [d.get('Average', 0) for d in metric_data]
        timestamps = [d.get('Timestamp') for d in metric_data]
        
        if not values or len(values) < 3:
            return {
                'metric': metric_name,
                'has_anomalies': False,
                'anomalies': [],
                'message': 'No valid values for analysis'
            }
        
        # Calculate statistical measures
        mean = statistics.mean(values)
        
        if len(values) >= 2:
            std_dev = statistics.stdev(values)
        else:
            std_dev = 0
        
        median = statistics.median(values)
        min_val = min(values)
        max_val = max(values)
        
        # Detect anomalies using 2-sigma rule (95% confidence)
        anomalies = []
        spikes = []
        drops = []
        
        threshold_high = mean + (2 * std_dev)
        threshold_low = mean - (2 * std_dev) if mean - (2 * std_dev) > 0 else 0
        
        for i, (value, timestamp) in enumerate(zip(values, timestamps)):
            if value > threshold_high:
                deviation_percent = ((value - mean) / mean * 100) if mean > 0 else 0
                anomaly = {
                    'timestamp': timestamp.isoformat() if timestamp else 'Unknown',
                    'value': round(value, 2),
                    'expected_range': f'{round(threshold_low, 2)} - {round(threshold_high, 2)}',
                    'deviation_from_mean': round(value - mean, 2),
                    'deviation_percent': round(deviation_percent, 2),
                    'type': 'SPIKE',
                    'severity': 'HIGH' if value > mean + (3 * std_dev) else 'MEDIUM'
                }
                anomalies.append(anomaly)
                spikes.append(anomaly)
            
            elif value < threshold_low and metric_name not in ['error', '4xx', '5xx']:
                # Only count drops as anomalies for non-error metrics
                # (for errors, low values are good)
                deviation_percent = ((mean - value) / mean * 100) if mean > 0 else 0
                anomaly = {
                    'timestamp': timestamp.isoformat() if timestamp else 'Unknown',
                    'value': round(value, 2),
                    'expected_range': f'{round(threshold_low, 2)} - {round(threshold_high, 2)}',
                    'deviation_from_mean': round(value - mean, 2),
                    'deviation_percent': round(deviation_percent, 2),
                    'type': 'DROP',
                    'severity': 'MEDIUM'
                }
                anomalies.append(anomaly)
                drops.append(anomaly)
        
        # Calculate trend (increasing, decreasing, stable)
        if len(values) >= 5:
            first_half = values[:len(values)//2]
            second_half = values[len(values)//2:]
            
            first_avg = statistics.mean(first_half)
            second_avg = statistics.mean(second_half)
            
            change_percent = ((second_avg - first_avg) / first_avg * 100) if first_avg > 0 else 0
            
            if change_percent > 20:
                trend = 'INCREASING'
                trend_severity = 'WARNING'
            elif change_percent < -20:
                trend = 'DECREASING'
                trend_severity = 'INFO'
            else:
                trend = 'STABLE'
                trend_severity = 'OK'
        else:
            trend = 'UNKNOWN'
            trend_severity = 'OK'
            change_percent = 0
        
        # Detect sudden changes (point-to-point)
        sudden_changes = []
        for i in range(1, len(values)):
            prev_value = values[i-1]
            curr_value = values[i]
            
            if prev_value > 0:
                change = ((curr_value - prev_value) / prev_value) * 100
                if abs(change) > 50:  # 50% change threshold
                    sudden_changes.append({
                        'from_timestamp': timestamps[i-1].isoformat() if timestamps[i-1] else 'Unknown',
                        'to_timestamp': timestamps[i].isoformat() if timestamps[i] else 'Unknown',
                        'from_value': round(prev_value, 2),
                        'to_value': round(curr_value, 2),
                        'change_percent': round(change, 2),
                        'type': 'SPIKE' if change > 0 else 'DROP'
                    })
        
        return {
            'metric': metric_name,
            'has_anomalies': len(anomalies) > 0,
            'anomalies_count': len(anomalies),
            'anomalies': anomalies,
            'spikes': spikes,
            'drops': drops,
            'sudden_changes': sudden_changes,
            'statistics': {
                'mean': round(mean, 2),
                'median': round(median, 2),
                'std_dev': round(std_dev, 2),
                'min': round(min_val, 2),
                'max': round(max_val, 2),
                'threshold_high': round(threshold_high, 2),
                'threshold_low': round(threshold_low, 2)
            },
            'trend': {
                'direction': trend,
                'severity': trend_severity,
                'change_percent': round(change_percent, 2) if 'change_percent' in locals() else 0
            },
            'data_points': len(values)
        }
    
    except Exception as e:
        return {
            'metric': metric_name,
            'has_anomalies': False,
            'anomalies': [],
            'error': str(e)
        }


def analyze_all_metrics_for_anomalies(metrics_data: Dict[str, List[Dict]]) -> Dict[str, Any]:
    """
    Analyze all metrics for anomalies and provide summary.
    
    Args:
        metrics_data: Dictionary of metric name to data points
    
    Returns:
        Dictionary containing comprehensive anomaly analysis
    """
    all_anomalies = {}
    summary = {
        'total_anomalies': 0,
        'metrics_with_anomalies': [],
        'spikes_detected': 0,
        'drops_detected': 0,
        'sudden_changes': 0,
        'severity_breakdown': {
            'HIGH': 0,
            'MEDIUM': 0,
            'LOW': 0
        }
    }
    
    metric_name_map = {
        'cpu_utilization': 'CPU',
        'memory_utilization': 'Memory',
        'latency': 'Latency',
        'request_count': 'Requests',
        'http_4xx': '4xx Errors',
        'http_5xx': '5xx Errors'
    }
    
    for metric_key, metric_data in metrics_data.items():
        if metric_data and len(metric_data) > 0:
            display_name = metric_name_map.get(metric_key, metric_key)
            analysis = detect_metric_anomalies(metric_data, display_name)
            
            if analysis.get('has_anomalies'):
                all_anomalies[metric_key] = analysis
                summary['metrics_with_anomalies'].append(display_name)
                summary['total_anomalies'] += analysis.get('anomalies_count', 0)
                summary['spikes_detected'] += len(analysis.get('spikes', []))
                summary['drops_detected'] += len(analysis.get('drops', []))
                summary['sudden_changes'] += len(analysis.get('sudden_changes', []))
                
                # Count severity
                for anomaly in analysis.get('anomalies', []):
                    severity = anomaly.get('severity', 'LOW')
                    summary['severity_breakdown'][severity] = summary['severity_breakdown'].get(severity, 0) + 1
    
    return {
        'summary': summary,
        'detailed_analysis': all_anomalies,
        'has_critical_anomalies': summary['severity_breakdown']['HIGH'] > 0,
        'has_any_anomalies': summary['total_anomalies'] > 0
    }

