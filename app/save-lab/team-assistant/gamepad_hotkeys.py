"""Read-only XInput shortcut; no injected input and no exclusive controller access."""
import ctypes
import threading
from shortcut_config import BUTTONS,DEFAULT_GAMEPAD

RIGHT_THUMB=0x0080
TRIGGER_THRESHOLD=128

class ComboLatch:
 def __init__(self,tokens=None):self.held=False;self.tokens=tokens or ['RT','R3']
 def update(self,states):
  def match(state):
   trigger,buttons=state[:2];left=state[2] if len(state)>2 else 0
   return all(trigger>=TRIGGER_THRESHOLD if token=='RT' else left>=TRIGGER_THRESHOLD if token=='LT' else bool(buttons&BUTTONS.get(token,0)) for token in self.tokens)
  pressed=any(match(state) for state in states)
  fired=pressed and not self.held;self.held=pressed;return bool(fired)

class GamepadHotkeys(threading.Thread):
 def __init__(self,events,reader=None,bindings=None):
  super().__init__(daemon=True,name='gamepad');self.events=events;self.reader=reader;self.stopped=threading.Event()
  self.latches={a:ComboLatch(tokens) for a,tokens in (bindings or DEFAULT_GAMEPAD).items() if tokens};self.latch=self.latches.get('toggle')
 def poll_once(self):
  states=self.reader()
  for action,latch in self.latches.items():
   if latch.update(states):self.events.put((action,None))
 def run(self):
  if self.reader is None:
   from ctypes import wintypes as W
   class Gamepad(ctypes.Structure):
    _fields_=[('buttons',W.WORD),('left_trigger',W.BYTE),('right_trigger',W.BYTE),('lx',ctypes.c_short),('ly',ctypes.c_short),('rx',ctypes.c_short),('ry',ctypes.c_short)]
   class State(ctypes.Structure):_fields_=[('packet',W.DWORD),('pad',Gamepad)]
   get_state=None
   for name in ('xinput1_4.dll','xinput1_3.dll','xinput9_1_0.dll'):
    try:get_state=ctypes.WinDLL(name).XInputGetState;break
    except (OSError,AttributeError):pass
   if get_state is None:return
   get_state.argtypes=[W.DWORD,ctypes.POINTER(State)];get_state.restype=W.DWORD
   def read():
    result=[]
    for slot in range(4):
     state=State()
     if get_state(slot,ctypes.byref(state))==0:result.append((state.pad.right_trigger,state.pad.buttons,state.pad.left_trigger))
    return result
   self.reader=read
  while not self.stopped.is_set():
   self.poll_once();self.stopped.wait(.05)
 def close(self):self.stopped.set()
