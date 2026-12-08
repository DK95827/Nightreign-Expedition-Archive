"""Bounded comparison logs. Only whitelisted metrics; no keys or packet contents."""
import datetime,json,logging,logging.handlers
class NetworkLog:
 def __init__(self,folder,max_bytes=4*1024*1024):
  folder.mkdir(parents=True,exist_ok=True);self.handler=logging.handlers.RotatingFileHandler(folder/'network-comparison.jsonl',maxBytes=max_bytes,backupCount=2,encoding='utf8');self.handler.setFormatter(logging.Formatter('%(message)s'))
 def write(self,message):
  fields=['steamId','connectionState','steamPing','steamJitter','steamSamples','steamNote','etwPing','etwJitter','etwSamples','etwAgeSeconds','etwNote','endpointSource','sampleWindow','connectionQuality','qualitySource']
  payload={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'),'gamePid':message.get('gamePid'),'state':message.get('state'),'error':str(message.get('error',''))[:500],'peers':[{key:p.get(key) for key in fields} for p in message.get('peers',[])]}
  self.handler.emit(logging.LogRecord('network',logging.INFO,'',0,json.dumps(payload,ensure_ascii=False,separators=(',',':')),(),None))
 def close(self):self.handler.close()
