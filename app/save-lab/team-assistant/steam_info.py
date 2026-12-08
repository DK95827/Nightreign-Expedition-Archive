"""Public Steam profile lookups, once per connection, off the UI thread."""
import concurrent.futures,hashlib,json,re,threading,time,urllib.request,urllib.error
from urllib.parse import urlencode
APPID=2622380
FIELDS={'styles':'流派','ce':'CE类型','steam':'Steam昵称／ID','encounters':'同场次数','historyCe':'历史CE记录','notes':'玩家标注','playtime':'游戏时长','etwPing':'Ping','quality':'连接质量','friends':'好友关系'}
DEFAULT_FIELDS=['styles','ce','steam','encounters','historyCe','notes','etwPing']

def parse_minutes(html):
 match=re.search(r'\bg_rgGames\s*=\s*(\[.*?\])\s*;',html,re.S)
 if match:
  try:
   for game in json.loads(match.group(1)):
    if int(game.get('appid',0))==APPID:
     value=game.get('playtime_forever')
     if value is not None:return int(value)
     if game.get('hours_forever') is not None:return round(float(str(game['hours_forever']).replace(',',''))*60)
  except (ValueError,TypeError):pass
 return None

def get_url(url):
 # Do not include a request URL or exception text in user messages/logs: it may contain the key.
 request=urllib.request.Request(url,headers={'User-Agent':'NightreignTeamAssistant/1.0'})
 with urllib.request.urlopen(request,timeout=8) as response:return response.read(4_000_000).decode('utf8','replace')

def fetch_account(sid,key,wanted):
 result={}
 if 'playtime' in wanted:
  try:
   if key:
    body=json.loads(get_url('https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?'+urlencode({'key':key,'steamid':sid,'include_appinfo':'true','appids_filter[0]':APPID})))
    games=body.get('response',{}).get('games',[]);game=next((g for g in games if g.get('appid')==APPID),None)
    result['playtime']=str(round(game['playtime_forever']/60,1))+'小时' if game else '未公开或未找到'
   else:
    minutes=parse_minutes(get_url('https://steamcommunity.com/profiles/'+sid+'/games?tab=all'))
    result['playtime']=str(round(minutes/60,1))+'小时' if minutes is not None else '未公开或未找到'
  except Exception:result['playtime']='查询失败'
 if 'friends' in wanted:
  if not key:result['friendStatus']='需要API Key'
  else:
   try:
    body=json.loads(get_url('https://api.steampowered.com/ISteamUser/GetFriendList/v1/?'+urlencode({'key':key,'steamid':sid,'relationship':'friend'})))
    if 'friendslist' not in body:result['friendStatus']='未知'
    else:result.update(friendStatus='ok',friends=[str(g['steamid']) for g in body['friendslist'].get('friends',[])])
   except urllib.error.HTTPError as exc:result['friendStatus']='私密或无权限' if exc.code in (401,403) else '查询失败'
   except Exception:result['friendStatus']='查询失败'
 return result

def relationship(a,b,accounts):
 left=accounts.get(str(a),{});right=accounts.get(str(b),{})
 if str(b) in left.get('friends',[]) or str(a) in right.get('friends',[]):return '疑似组队'
 return ''

class SteamInfo:
 def __init__(self,events,enabled=True):
  self.events=events;self.enabled=enabled;self.lock=threading.RLock();self.accounts={};self.cache={};self.issued=set();self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=2) if enabled else None
 def request(self,ids,key,wanted):
  wanted=tuple(sorted(set(wanted)&{'playtime','friends'}));key=key.strip();ids={str(s) for s in ids if re.fullmatch(r'7656119\d{10}',str(s))}
  if not self.enabled or not wanted:return
  signature=(hashlib.sha256(key.encode()).hexdigest(),wanted)
  with self.lock:
   self.issued={token for token in self.issued if token[0] in ids}
   for sid in ids:
    token=(sid,signature)
    if token in self.issued:continue
    self.issued.add(token);cached=self.cache.get(token)
    if cached and time.monotonic()-cached[0]<3600:self.accounts[sid]=cached[1];continue
    self.accounts[sid]={}
    future=self.pool.submit(fetch_account,sid,key,wanted)
    future.add_done_callback(lambda f,t=token:self.done(t,f))
 def done(self,token,future):
  if future.cancelled():return
  try:value=future.result()
  except Exception:value={'playtime':'查询失败','friendStatus':'查询失败'}
  with self.lock:
   self.cache[token]=(time.monotonic(),value)
   if token in self.issued:self.accounts[token[0]]=value
  self.events.put(('steam_info',None))
 def snapshot(self):
  with self.lock:return dict(self.accounts)
 def close(self):
  if self.pool:self.pool.shutdown(wait=False,cancel_futures=True)
