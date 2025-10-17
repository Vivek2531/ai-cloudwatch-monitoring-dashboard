import boto3
import datetime
from typing import Dict, List, Any, Optional
from botocore.exceptions import ClientError, BotoCoreError


async def fetch_recent_logs(log_group_name: str, minutes: int = 60, limit: int = 100) -> Dict[str, Any]:
    """
    Fetch recent logs from CloudWatch Logs with error pattern analysis.
    
    Args:
        log_group_name: CloudWatch Logs group name
        minutes: Time range in minutes (default: 60)
        limit: Maximum number of log entries to fetch (default: 100)
    
    Returns:
        Dictionary containing log entries and analysis
    
    Raises:
        RuntimeError: If CloudWatch Logs API call fails
    """
    try:
        logs_client = boto3.client("logs")
        end_time = int(datetime.datetime.utcnow().timestamp() * 1000)
        start_time = int((datetime.datetime.utcnow() - datetime.timedelta(minutes=minutes)).timestamp() * 1000)
        
        # Get log streams
        try:
            streams_response = logs_client.describe_log_streams(
                logGroupName=log_group_name,
                orderBy='LastEventTime',
                descending=True,
                limit=5  # Get last 5 active streams
            )
            log_streams = streams_response.get('logStreams', [])
        except ClientError as e:
            if e.response['Error']['Code'] == 'ResourceNotFoundException':
                return {
                    'log_group': log_group_name,
                    'exists': False,
                    'message': f'Log group {log_group_name} not found',
                    'entries': [],
                    'analysis': {
                        'total_logs': 0,
                        'error_count': 0,
                        'warning_count': 0,
                        'error_patterns': []
                    }
                }
            raise
        
        if not log_streams:
            return {
                'log_group': log_group_name,
                'exists': True,
                'message': 'No log streams found',
                'entries': [],
                'analysis': {
                    'total_logs': 0,
                    'error_count': 0,
                    'warning_count': 0,
                    'error_patterns': []
                }
            }
        
        # Fetch logs from streams
        all_events = []
        for stream in log_streams[:3]:  # Check top 3 most recent streams
            stream_name = stream['logStreamName']
            try:
                events_response = logs_client.get_log_events(
                    logGroupName=log_group_name,
                    logStreamName=stream_name,
                    startTime=start_time,
                    endTime=end_time,
                    limit=limit,
                    startFromHead=False  # Get most recent first
                )
                events = events_response.get('events', [])
                all_events.extend(events)
            except Exception as e:
                continue
        
        # Sort by timestamp descending (most recent first)
        all_events.sort(key=lambda x: x.get('timestamp', 0), reverse=True)
        all_events = all_events[:limit]  # Limit total events
        
        # Analyze logs for errors and patterns
        error_count = 0
        warning_count = 0
        error_patterns = {}
        
        error_keywords = ['error', 'exception', 'failed', 'failure', 'fatal']
        warning_keywords = ['warn', 'warning', 'deprecated']
        
        for event in all_events:
            message = event.get('message', '').lower()
            
            # Count errors
            if any(keyword in message for keyword in error_keywords):
                error_count += 1
                # Extract error pattern
                for keyword in error_keywords:
                    if keyword in message:
                        error_patterns[keyword] = error_patterns.get(keyword, 0) + 1
            
            # Count warnings
            if any(keyword in message for keyword in warning_keywords):
                warning_count += 1
        
        # Format entries for display
        formatted_entries = []
        for event in all_events[:50]:  # Show top 50
            timestamp = datetime.datetime.fromtimestamp(event['timestamp'] / 1000)
            message = event.get('message', '')
            
            # Determine log level
            message_lower = message.lower()
            if any(kw in message_lower for kw in error_keywords):
                level = 'ERROR'
            elif any(kw in message_lower for kw in warning_keywords):
                level = 'WARNING'
            else:
                level = 'INFO'
            
            formatted_entries.append({
                'timestamp': timestamp.isoformat(),
                'level': level,
                'message': message[:500],  # Truncate long messages
                'full_message': message
            })
        
        return {
            'log_group': log_group_name,
            'exists': True,
            'time_range_minutes': minutes,
            'entries': formatted_entries,
            'analysis': {
                'total_logs': len(all_events),
                'error_count': error_count,
                'warning_count': warning_count,
                'error_patterns': [
                    {'pattern': k, 'count': v}
                    for k, v in sorted(error_patterns.items(), key=lambda x: x[1], reverse=True)
                ],
                'error_rate': round((error_count / len(all_events) * 100), 2) if all_events else 0
            }
        }
    
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_msg = e.response.get('Error', {}).get('Message', str(e))
        raise RuntimeError(f"CloudWatch Logs API error ({error_code}): {error_msg}")
    
    except BotoCoreError as e:
        raise RuntimeError(f"AWS connection error: {str(e)}")
    
    except Exception as e:
        raise RuntimeError(f"Unexpected error fetching logs: {str(e)}")


async def search_logs(log_group_name: str, search_pattern: str, minutes: int = 60) -> Dict[str, Any]:
    """
    Search logs for specific patterns using CloudWatch Logs Insights.
    
    Args:
        log_group_name: CloudWatch Logs group name
        search_pattern: Pattern to search for
        minutes: Time range in minutes
    
    Returns:
        Dictionary containing search results
    """
    try:
        logs_client = boto3.client("logs")
        end_time = int(datetime.datetime.utcnow().timestamp())
        start_time = int((datetime.datetime.utcnow() - datetime.timedelta(minutes=minutes)).timestamp())
        
        # Simple query for pattern search
        query = f"""
        fields @timestamp, @message
        | filter @message like /{search_pattern}/
        | sort @timestamp desc
        | limit 100
        """
        
        response = logs_client.start_query(
            logGroupName=log_group_name,
            startTime=start_time,
            endTime=end_time,
            queryString=query
        )
        
        query_id = response['queryId']
        
        # Wait for query to complete (max 5 seconds)
        import time
        max_attempts = 10
        for _ in range(max_attempts):
            result = logs_client.get_query_results(queryId=query_id)
            if result['status'] == 'Complete':
                return {
                    'pattern': search_pattern,
                    'matches': len(result.get('results', [])),
                    'results': result.get('results', [])[:50]  # Top 50 matches
                }
            time.sleep(0.5)
        
        return {
            'pattern': search_pattern,
            'matches': 0,
            'results': [],
            'message': 'Query timeout'
        }
    
    except Exception as e:
        return {
            'pattern': search_pattern,
            'matches': 0,
            'results': [],
            'error': str(e)
        }

