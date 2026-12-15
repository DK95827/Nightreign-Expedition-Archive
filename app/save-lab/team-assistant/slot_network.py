"""Read only opening slot evidence from Steam's existing game IPC diagnostics."""
import hashlib
import re
import struct
import subprocess
import time
import zlib
from pathlib import Path

BASE = 76561197960265728
DECODER_SHA = 'd8ba90d2b1c477474c45f0f96e10b3f589c70f89a8049f607c5b4de56240bd87'
METHODS = ('ReadP2PPacket', 'SendP2PPacket')
PACKET = re.compile(r'\[U:1:(\d+)\].*?(\d+) bytes \[([0-9a-fA-F. ]+)\]')
LOBBY = re.compile(r'(?:GetLobbyOwner|GetLobbyMemberByIndex)\( \[L:1:(\d+)\]')


def local_decoder(folder):
    # A machine-local reference only. Never search Downloads or copy a binary.
    ref = folder / 'local-decoder.path'
    try:
        if ref.is_file() and ref.stat().st_size <= 4096:
            name = ref.read_text(encoding='utf-8-sig').strip()
            candidate = Path(name)
            if (candidate.is_absolute() and not name.startswith(chr(92)*2)
                    and candidate.name.lower() == 'omnitreign.decoder.exe'):
                return candidate
    except (OSError, ValueError, UnicodeError):
        pass
    return folder / 'Omnitreign.Decoder.exe'


def decode_batch(exe, requests):
    # Only candidate opening frames. No account IDs or log text sent to the provider.
    if not requests:
        return []
    if hashlib.sha256(exe.read_bytes()).hexdigest() != DECODER_SHA:
        raise ValueError('本地编号解码组件版本不匹配')
    payload = b''.join(struct.pack('<4sB16sI', b'OD95', 0, iv, len(body)) + body
                       for iv, body in requests)
    data = subprocess.run([str(exe)], input=payload, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=2, check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout
    out = []
    for _, body in requests:
        n = len(body)
        if len(data) < n+5 or data[:5] != struct.pack('<BI', 0, n):
            raise ValueError('本地编号解码响应异常')
        out.append(data[5:5+n])
        data = data[5+n:]
    if data:
        raise ValueError('本地编号解码响应长度异常')
    return out


def slot(body, inbound):
    if type(inbound) is not bool:
        return
    if len(body) == 12 and body[0] & 1 and body[5] & 15 == 3:
        message = body[7:]
    elif len(body) == 6 and not body[0] & 1:
        message = body[1:]
    else:
        return
    kind, number = struct.unpack('<BI', message)
    if kind in (7, 39) and number in (1, 2, 3):
        return ('peer' if (kind == 39) == inbound else 'self', number)


def fragments(raw, size):
    parts = raw.split('...')
    if len(parts) > 2:
        return
    try:
        head = bytes.fromhex(parts[0])
        tail = bytes.fromhex(parts[-1]) if len(parts)==2 else b''
    except ValueError:
        return
    if len(parts) == 1 and len(head) != size:
        return
    remaining = head
    while len(remaining) >= 2:
        n = int.from_bytes(remaining[:2], 'little') & 2047
        if n < 2 or n > len(remaining):
            break
        yield remaining[:n]
        remaining = remaining[n:]
    if len(parts) != 2 or len(head) != 16 or head[1] & 192 != 128:
        return
    if len(tail) != 16:
        return
    # Steam abbreviates aggregates. A final 20-byte frame still exposes all
    # 16 bytes of its checked body. Never accept a counter without the CRC.
    rest = size - (int.from_bytes(head[:2], 'little') & 2047)
    counter = int.from_bytes(head[2:4], 'big')
    if rest >= 14 and tail[2:4] == b'\x0e\x80':
        yield tail[2:]
    if counter <= 64 and rest >= 20:
        for delta in range(1, min(15, 1+(rest-20)//8)+1):
            yield b'\x14\x80' + (counter+delta).to_bytes(2, 'big') + tail


class IdentityChecks:
    """One opening only. Equipment can veto, never assign an account on its own."""
    def __init__(self):
        self.direct = set()
        self.gear = {}
        self.roster = {}
        self.fragments = {}
        self.nicknames = {}
        self.nickname_conflicts = set()
        self.invalid = False

    def nickname(self, who, message):
        payload = message[1:]
        if len(payload) != 48:
            self.nickname_conflicts.add(who)
            return
        try:
            text = payload[12:].decode('utf-16le', 'strict')
        except UnicodeDecodeError:
            self.nickname_conflicts.add(who)
            return
        name = text.split('\0', 1)[0]
        if '\ufffd' in name:
            self.nickname_conflicts.add(who)
            return
        if who in self.nickname_conflicts:
            return
        previous = self.nicknames.get(who)
        if previous is None:
            self.nicknames[who] = name
        elif previous != name:
            self.nickname_conflicts.add(who)

    def consume(self, peer, inbound, body):
        if not body or type(inbound) is not bool:
            return
        hit = slot(body, inbound)
        if hit:
            self.direct.add((peer, *hit))
            return
        if body[0] & 1:
            if len(body) < 8 or body[5] & 15 not in (3, 7):
                return
            msg = body[7:]
            if body[5] & 15 == 7:
                if len(msg) <= 10:
                    return
                group, offset, size = struct.unpack_from('>HII',msg)
                part = msg[10:]
                if size not in (433, 1310) or offset + len(part) > size:
                    return
                key = (peer, inbound, group, size)
                if key not in self.fragments and len(self.fragments) >= 12:
                    return
                buf, filled = self.fragments.setdefault(key, (bytearray(size), bytearray(size)))
                for pos, byte in enumerate(part,offset):
                    if filled[pos] and buf[pos] != byte:
                        self.invalid = True
                        return
                    buf[pos], filled[pos] = byte, 1
                if 0 in filled:
                    return
                del self.fragments[key]
                msg = bytes(buf)
        else:
            msg = body[1:]
        if len(msg) == 433 and msg[0] == 0x62:
            who = peer if inbound else None
            digest = hashlib.sha256(msg[1:]).digest()
            if self.gear.setdefault(who, digest) != digest:
                self.invalid = True
        elif len(msg) == 1310 and msg[:2] == bytes((0x63, 3)):
            table = {}
            for start in range(2,1310,436):
                number, = struct.unpack_from('<I',msg,start)
                table[number] = hashlib.sha256(msg[start+4:start+436]).digest()
            if set(table) != {1,2,3} or (self.roster and table != self.roster):
                self.invalid = True
            else:
                self.roster = table
        elif msg and msg[0] == 0x60:
            self.nickname(peer if inbound else None, msg)

    def nickname_summary(self):
        conflicts = {'self' if who is None else str(who) for who in self.nickname_conflicts}
        names = {}
        for who, name in sorted(self.nicknames.items(), key=lambda item: '' if item[0] is None else str(item[0])):
            if who in self.nickname_conflicts:
                continue
            names['self' if who is None else str(who)] = name
        return names, sorted(conflicts)

    def conflict(self):
        accounts, slots = {}, {}
        for peer, role, number in self.direct:
            who = peer if role == 'peer' else None
            if accounts.setdefault(who, number) != number or slots.setdefault(number, who) != who:
                return True
            if self.roster and who in self.gear and self.roster[number] != self.gear[who]:
                return True
        return self.invalid


class Opening:
    def __init__(self):
        self.lobby = None
        self.nonces = {}
        self.pending = set()
        self.hits = set()
        self.started = 0
        self.opened = None
        self.invalid = False
        self.processed = set()
        self.attempted = 0
        self.proofs = IdentityChecks()

    def feed(self, line):
        if 'nightreign.exe:' not in line:
            return
        if 'LeaveLobby(' in line:
            self.__init__()
            return
        match = LOBBY.search(line)
        if match:
            lobby = int(match[1])
            if self.lobby not in (None, lobby):
                self.__init__()
            self.lobby = lobby
            return
        if 'EndAuthSession(' in line:
            m = re.search(r'\[U:1:(\d+)\]', line)
            if m and str(BASE + int(m[1])) in self.nonces:
                self.__init__()
            return
        inbound = 'ReadP2PPacket( 1201, 30,' in line
        if not inbound and not ('SendP2PPacket(' in line and ', 30, )' in line):
            return
        if '= 1,' not in line or self.invalid:
            return
        match = PACKET.search(line)
        if not match or not 0 < int(match[1]) < 2**32 or not 14 <= int(match[2]) <= 1200:
            return
        peer = str(BASE + int(match[1]))
        complete = '...' not in match[3]
        for b in fragments(match[3], int(match[2])):
            if len(b) == 14 and b[1] & 64:
                nonce = int.from_bytes(b[2:6], 'big')
                if not nonce:
                    continue
                if not self.started:
                    self.started = time.monotonic()
                    self.opened = time.time()
                pair = self.nonces.setdefault(peer, {})
                if pair.get(inbound, nonce) != nonce or len(self.nonces) > 2:
                    self.invalid = True
                    return
                pair[inbound] = nonce
            elif (peer in self.nonces and (len(b) in (14, 20) or (complete and 26 <= len(b) <= 1200)) and b[1] & 192 == 128
                  and int.from_bytes(b[2:4], 'big') <= 80):
                key = peer, inbound, b
                if key not in self.processed:
                    self.pending.add(key)
                    if len(self.pending) + len(self.processed) > 1024:
                        self.invalid = True
                        return

    def resolve(self, exe):
        if len(self.pending) > 1024:
            self.invalid = True
        if self.invalid or not self.lobby or not self.started or time.monotonic()-self.started > 240:
            return
        batch, keys = [], []
        for peer, inbound, b in sorted(self.pending):
            pair = self.nonces[peer]
            if len(set(pair.values())) != 2:
                continue
            hi, lo = sorted(pair.values(), reverse=True)
            iv = struct.pack('>IIQ', hi, lo, int.from_bytes(b[2:4], 'big') << 16)
            batch.append((iv, b[4:]))
            keys.append((peer, inbound, b))
        self.attempted += len(batch)
        if self.attempted > 4096:
            self.invalid = True
            return
        for i in range(0, len(batch), 96):
            decoded = decode_batch(exe, batch[i:i+96])
            if len(decoded) != len(keys[i:i+96]):
                return
            for key, plain in zip(keys[i:i+96], decoded):
                self.pending.discard(key)
                if len(plain) != len(key[2])-4 or zlib.crc32(plain[4:]) != int.from_bytes(plain[:4], 'little'):
                    continue
                self.processed.add(key)
                self.proofs.consume(key[0],key[1],plain[4:])
                self.hits.update(self.proofs.direct)
        if self.proofs.conflict():
            self.invalid = True
            return
        if len(self.nonces) != 2 or any(len(set(p.values())) != 2 for p in self.nonces.values()):
            return
        nicknames, nickname_conflicts = self.proofs.nickname_summary()
        if not self.hits and not nicknames:
            return
        token = hashlib.sha256(repr(sorted((k, sorted(v.items())) for k,v in self.nonces.items())).encode()).hexdigest()
        proof = dict(opened=self.opened, lobby=self.lobby, peers=sorted(self.nonces),
                     hits=sorted(self.hits), nicknames=nicknames, token=token)
        if nickname_conflicts:
            proof['nicknameConflicts'] = nickname_conflicts
        return proof


class SlotReader:
    """Called on the existing bridge worker, never on the Tk event loop."""
    def __init__(self):
        self.exe = local_decoder(Path(__file__).resolve().parent/'bin')
        self.steam = None
        self.pid = None
        self.capture = None
        self.reset()

    def reset(self):
        if self.capture:
            self.capture.close()
            self.capture=None
        self.opening = Opening()
        self.offset = None
        self.partial = b''
        self.anchor = b''

    def start_at_end(self, path):
        # Mark the log *before* adding filters. Do not re-date a prior lobby.
        self.reset()
        try:
            with path.open('rb') as f:
                self.offset = f.seek(0, 2)
                f.seek(max(0, self.offset-48))
                self.anchor = f.read(self.offset-f.tell())
        except FileNotFoundError:
            self.offset = 0

    def close(self):
        if self.capture:
            self.capture.close()
            self.capture=None
        self.__init__()

    def poll(self, item, locked):
        import winreg
        if self.pid != item['gamePid']:
            self.close()
            self.pid = item['gamePid']
        if locked:
            if self.capture:
                self.close()
            return
        if not self.exe.is_file():
            return
        active = item.get('activeFilter') or ''
        if not active or not re.fullmatch('[A-Za-z0-9_,]+', active):
            return
        # PeerBridge owns the IPC log filter and includes these two methods from
        # its first setup. Never add or restore filters from the match lifecycle:
        # invoking steam.exe to change log_ipc can raise Steam's main window.
        if not set(METHODS).issubset(active.split(',')):
            return
        if self.steam is None:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                self.steam = Path(winreg.QueryValueEx(key, 'SteamPath')[0])
        path = self.steam/'logs/ipc_SteamClient.log'
        # Relayed frames may arrive on unrelated UDP ports. IPC remains
        # authoritative for the SteamID and direction of each matching frame.
        if not self.capture:
            from npcap_slots import Capture
            self.capture=Capture()
        self.capture.poll(self.pid, bool(item.get('peers') or item.get('lobbyPeers')))
        item['captureHealth']={'state':self.capture.state,'adapters':len(self.capture.sources)}
        with path.open('rb') as f:
            end = f.seek(0, 2)
            if self.offset is None:
                self.start_at_end(path)
                return
            f.seek(max(0,self.offset-len(self.anchor)))
            if end < self.offset or f.read(len(self.anchor)) != self.anchor:
                self.start_at_end(path)
                return
            if end-self.offset > 4194304:
                self.reset()
                self.offset = end
                return
            f.seek(self.offset)
            chunk = f.read(end-self.offset)
            self.offset = f.tell()
            self.anchor = (self.anchor+chunk)[-48:]
        lines = (self.partial+chunk).split(b'\n')
        self.partial = lines.pop()[-8192:]
        for raw in lines:
            if b'nightreign.exe:' in raw:
                line=raw.decode('ascii','ignore')
                before=self.opening.nonces
                self.opening.feed(line)
                if before is not self.opening.nonces:
                    self.capture.join.lines.clear()
                    self.capture.join.cache.clear()
                    self.capture.join.matched=0
                if self.capture.state=='active':
                    self.capture.join.add_line(line,PACKET)
        self.capture.join.flush(self.opening)
        item['captureHealth'].update(joined=self.capture.join.matched,
                                     handshakePeers=len(self.opening.nonces))
        proof=self.opening.resolve(self.exe)
        item['captureHealth']['numberEvidence']=len(self.opening.hits)
        if proof:
            item['captureHealth']['nicknameEvidence']=len(proof.get('nicknames', {}))
        return proof
