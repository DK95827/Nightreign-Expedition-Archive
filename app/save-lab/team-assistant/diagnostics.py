"""Bounded transition journal; unlike latest.json this survives a game exit."""
import json,logging,time
from logging.handlers import RotatingFileHandler
from pathlib import Path

class Journal:
 def __init__(self,folder):
  self.folder=Path(folder);self.logger=None;self.previous={}
 def write(self,event,value):
  signature=json.dumps(value,ensure_ascii=False,sort_keys=True)
  if self.previous.get(event)==signature:return
  self.previous[event]=signature
  try:
   if self.logger is None:
    self.folder.mkdir(parents=True,exist_ok=True)
    self.logger=logging.Logger('assistant-journal')
    handler=RotatingFileHandler(self.folder/'session-events.jsonl',maxBytes=2*1024*1024,backupCount=2,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(message)s'));self.logger.addHandler(handler)
   self.logger.info(json.dumps({'at':time.time(),'event':event,'value':value},ensure_ascii=False))
  except OSError:pass

 def close(self):
  if self.logger:
   for handler in self.logger.handlers[:]:handler.close();self.logger.removeHandler(handler)
   self.logger=None
