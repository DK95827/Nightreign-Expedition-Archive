"""Human-editable keyboard/controller bindings shared by settings and listeners."""
import copy
ACTIONS={'toggle':'显示／隐藏浮窗','display_mode':'全部／已选项目','refresh':'刷新数据'}
MODIFIERS={'Ctrl':2,'Alt':1,'Shift':4,'Win':8}
KEYS={**{'F'+str(i):0x6f+i for i in range(1,13)},**{chr(i):i for i in range(65,91)},**{str(i):48+i for i in range(10)},'Insert':0x2d,'Home':0x24,'End':0x23,'PageUp':0x21,'PageDown':0x22,'Pause':0x13}
BUTTONS={'上':1,'下':2,'左':4,'右':8,'START':0x10,'BACK':0x20,'L3':0x40,'R3':0x80,'LB':0x100,'RB':0x200,'A':0x1000,'B':0x2000,'X':0x4000,'Y':0x8000}
PAD_KEYS=['LT','RT',*BUTTONS]
DEFAULT_KEYBOARD={a:{'modifiers':['Ctrl','Alt'],'key':key} for a,key in [('toggle','F10'),('display_mode','F9'),('refresh','F8')]}
DEFAULT_GAMEPAD={'toggle':[],'display_mode':['L3','R3'],'refresh':[]}
def keyboard_settings(settings):
 rows=copy.deepcopy(DEFAULT_KEYBOARD)
 old=settings.get('displayHotkey')
 if old in KEYS:rows['display_mode']['key']=old
 for a,r in settings.get('keyboardHotkeys',{}).items():
  if a in rows:rows[a]=copy.deepcopy(r)
 return rows
def gamepad_settings(settings):return {**copy.deepcopy(DEFAULT_GAMEPAD),**copy.deepcopy(settings.get('gamepadHotkeys',{}))}
def validate(keyboard,pads):
 seen={}
 for a in ACTIONS:
  r=keyboard.get(a,{});key=r.get('key');mods=r.get('modifiers')
  if key=='禁用':continue
  if key not in KEYS or not isinstance(mods,list) or not mods or any(m not in MODIFIERS for m in mods) or len(set(mods))!=len(mods):raise ValueError(ACTIONS[a]+'的键盘快捷键无效')
  signature=(frozenset(mods),key)
  if signature in seen:raise ValueError(ACTIONS[a]+'与'+ACTIONS[seen[signature]]+'使用了相同键盘快捷键')
  seen[signature]=a
 seen={}
 for a in ACTIONS:
  tokens=pads.get(a,[])
  if not tokens:continue
  if not isinstance(tokens,list) or not 2<=len(tokens)<=3 or len(set(tokens))!=len(tokens) or any(t not in PAD_KEYS for t in tokens):raise ValueError(ACTIONS[a]+'请设置不同的手柄组合按键')
  sig=frozenset(tokens)
  if any(sig<=other or other<=sig for other in seen):raise ValueError('手柄快捷键重复或包含另一组合，请换一组按键')
  seen[sig]=a
 return True
def keyboard_bindings(settings):
 rows=keyboard_settings(settings);pads=gamepad_settings(settings)
 try:validate(rows,pads)
 except ValueError:rows=copy.deepcopy(DEFAULT_KEYBOARD)
 result=[]
 for a,r in rows.items():
  if r['key']=='禁用':continue
  result.append((a,sum(MODIFIERS[m] for m in r['modifiers']),KEYS[r['key']]))
 return result
