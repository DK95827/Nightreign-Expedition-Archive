"""Shared result display and statistical eligibility; raw victory flags stay intact."""
import math

def is_interrupted(record):
 duration=record.get('durationMs')
 if isinstance(duration,(int,float)) and not isinstance(duration,bool) and math.isfinite(duration):return 0<=duration<720000
 minutes=record.get('minutes')
 return isinstance(minutes,(int,float)) and not isinstance(minutes,bool) and math.isfinite(minutes) and 0<=minutes<12

def outcome(record):return '中断' if is_interrupted(record) else '胜' if record['win'] else '败'
