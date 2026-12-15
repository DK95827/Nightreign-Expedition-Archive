// Independent Steam peer discovery using the original SteamP2PInfo method.
// No game injection, lobby joins, played-with changes or player messages.
using System;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32;
using Steamworks;

class PeerBridge
{
    static readonly ConcurrentQueue<Dictionary<string,object>> OverlayCommands=new ConcurrentQueue<Dictionary<string,object>>();
    static readonly AutoResetEvent CommandReady=new AutoResetEvent(false);
    static bool ValidProfile(Dictionary<string,object> cmd,int pid,out string sid) {
        sid="";object value,game;
        if(!cmd.TryGetValue("action",out value)||Convert.ToString(value)!="profile"||!cmd.TryGetValue("steamId",out value)||!cmd.TryGetValue("gamePid",out game))return false;
        int target;if(!Int32.TryParse(Convert.ToString(game),out target)||target!=pid||pid<=0)return false;
        sid=Convert.ToString(value);return Regex.IsMatch(sid,@"^7656119\d{10}$");
    }
    static void OpenRequestedProfiles(int pid) {
        Dictionary<string,object> cmd;
        while(OverlayCommands.TryDequeue(out cmd)) {
            string sid;if(!ValidProfile(cmd,pid,out sid))continue;
            try {
                SteamFriends.ActivateGameOverlayToWebPage("https://steamcommunity.com/profiles/"+sid+"/",EActivateGameOverlayToWebPageMode.k_EActivateGameOverlayToWebPageMode_Default);
                Emit(Row("type","overlay-requested","overlayEnabled",SteamUtils.IsOverlayEnabled()));
            } catch(Exception error){Emit(Row("type","overlay-error","steamId",sid,"error",error.Message));}
        }
    }
    static Dictionary<ulong,ulong> OldEndpoints = new Dictionary<ulong,ulong>();
    static Dictionary<ulong,Queue<double>> SteamSamples = new Dictionary<ulong,Queue<double>>();
    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError=true)]
    static extern IntPtr OpenProcess(uint access, bool inherit, int id);
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    // Toolhelp avoids the .NET performance-counter process inventory, which
    // can silently return an empty list even while the game is running.
    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential, CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
    struct ProcessEntry {
        public uint size,usage,pid; public UIntPtr heap; public uint module,threads,parent; public int priority; public uint flags;
        [System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.ByValTStr,SizeConst=260)] public string name;
    }
    [System.Runtime.InteropServices.DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr CreateToolhelp32Snapshot(uint flags,uint pid);
    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode,SetLastError=true)] static extern bool Process32FirstW(IntPtr snapshot,ref ProcessEntry entry);
    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode,SetLastError=true)] static extern bool Process32NextW(IntPtr snapshot,ref ProcessEntry entry);
    static List<int> ProcessIds(string name) {
        var result=new List<int>();IntPtr handle=CreateToolhelp32Snapshot(2,0);
        if(handle==new IntPtr(-1))throw new System.ComponentModel.Win32Exception(System.Runtime.InteropServices.Marshal.GetLastWin32Error());
        try {
            var row=new ProcessEntry();row.size=(uint)System.Runtime.InteropServices.Marshal.SizeOf(typeof(ProcessEntry));
            if(!Process32FirstW(handle,ref row))throw new System.ComponentModel.Win32Exception(System.Runtime.InteropServices.Marshal.GetLastWin32Error());
            do {if(String.Equals(row.name,name,StringComparison.OrdinalIgnoreCase))result.Add((int)row.pid);}while(Process32NextW(handle,ref row));
        } finally {CloseHandle(handle);}
        // Reuse the native tasklist inventory already used by the working
        // result listener when managed/Toolhelp enumeration omits the game.
        if(result.Count==0 && String.Equals(name,"nightreign.exe",StringComparison.OrdinalIgnoreCase)) {
            var start=new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"tasklist.exe"),"/FI \"IMAGENAME eq nightreign.exe\" /FO CSV /NH") {
                UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true
            };
            using(var process=Process.Start(start)) {
                if(!process.WaitForExit(5000)) {process.Kill();throw new TimeoutException("Game process inventory timed out");}
                string csv=process.StandardOutput.ReadToEnd();
                foreach(Match match in Regex.Matches(csv,"^\"nightreign[.]exe\",\"([0-9]+)\"",RegexOptions.Multiline|RegexOptions.IgnoreCase)) {
                    int value;if(Int32.TryParse(match.Groups[1].Value,out value)&&!result.Contains(value))result.Add(value);
                }
            }
        }
        return result;
    }
    const ulong BaseId = 76561197960265728UL;
    // One additive filter for the whole Steam session. Never add/restore
    // ReadP2PPacket/SendP2PPacket per match: each steam.exe -silent +log_ipc
    // forward can raise Steam's main window on current clients.
    const string Filter = "BeginAuthSession,EndAuthSession,LeaveLobby,SendClanChatMessage,JoinLobby,GetNumLobbyMembers,GetLobbyMemberByIndex,GetLobbyOwner,ReadP2PPacket,SendP2PPacket";
    static readonly Regex Pattern = new Regex(@"\[U:1:(\d+)\]");
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    static int SavedGamePid(string path) {
        if(!File.Exists(path))return 0;
        var data=Json.DeserializeObject(File.ReadAllText(path,Encoding.UTF8)) as Dictionary<string,object>;
        if(data==null||!data.ContainsKey("observedAt")||!data.ContainsKey("gamePid"))return 0;
        double age=(DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds-Convert.ToDouble(data["observedAt"],CultureInfo.InvariantCulture);
        if(age>10||age< -5)return 0;
        int value=Convert.ToInt32(data["gamePid"]);return value>0?value:0;
    }
    static readonly HashSet<ulong> Candidates = new HashSet<ulong>();
    static readonly Dictionary<ulong,long> AuthOrder = new Dictionary<ulong,long>();
    static long AuthSequence = 0;
    static readonly List<ulong> LobbyCandidates = new List<ulong>();
    static readonly List<IDisposable> LobbyHooks = new List<IDisposable>();
    static long Position = 0;
    static string Partial = "";
    static bool InitialReplay = true;
    static bool GameIpcSeen=false;
    static ulong MatchedLobby=0;
    static string GameInstance(int pid) {
        try { using(var game=Process.GetProcessById(pid))return pid+":"+game.StartTime.ToUniversalTime().Ticks; }
        catch(Exception) { return ""; }
    }
    static void RestorePeerCandidates(string inventoryFile,int pid,ulong own) {
        if(inventoryFile==null)return;
        string path=Path.Combine(Path.GetDirectoryName(inventoryFile),"peer-candidates.json");
        try {
            if(!File.Exists(path)||new FileInfo(path).Length>32768)return;
            var row=Json.DeserializeObject(File.ReadAllText(path,Encoding.UTF8)) as Dictionary<string,object>;
            if(row==null||!row.ContainsKey("gameInstance")||!row.ContainsKey("ownSteamId")||!row.ContainsKey("steamIds"))return;
            string instance=GameInstance(pid);
            if(instance.Length==0||Convert.ToString(row["gameInstance"])!=instance||Convert.ToString(row["ownSteamId"])!=own.ToString())return;
            var ids=row["steamIds"] as object[];
            if(ids==null||ids.Length>64)return;
            foreach(var raw in ids) { ulong id;if(UInt64.TryParse(Convert.ToString(raw),out id)&&id>BaseId&&id<BaseId+0x100000000UL&&id!=own)Candidates.Add(id); }
        } catch(IOException) {} catch(UnauthorizedAccessException) {} catch(ArgumentException) {}
    }
    static void SavePeerCandidates(string inventoryFile,int pid,ulong own,List<Dictionary<string,object>> peers) {
        if(inventoryFile==null||peers.Count==0)return;
        string instance=GameInstance(pid);if(instance.Length==0)return;
        string path=Path.Combine(Path.GetDirectoryName(inventoryFile),"peer-candidates.json");
        try {
            string text=Json.Serialize(Row("gameInstance",instance,"ownSteamId",own.ToString(),"steamIds",Candidates.Take(64).Select(x=>x.ToString()).ToArray()));
            if(File.Exists(path)&&File.ReadAllText(path,Encoding.UTF8)==text)return;
            string temporary=path+".tmp";File.WriteAllText(temporary,text,Encoding.UTF8);
            if(File.Exists(path))File.Replace(temporary,path,null);else File.Move(temporary,path);
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }
    static void ReadMatchedLobby(string path,int pid) {
        if(path==null||!File.Exists(path))return;
        var data=Json.DeserializeObject(File.ReadAllText(path,Encoding.UTF8)) as Dictionary<string,object>;
        if(data==null||!data.ContainsKey("gamePid")||Convert.ToInt32(data["gamePid"])!=pid||!data.ContainsKey("lobbyId"))return;
        ulong value;if(!UInt64.TryParse(Convert.ToString(data["lobbyId"]),out value))return;
        if(MatchedLobby!=value){LobbyCandidates.Clear();MatchedLobby=value;AddLobby(value);}
    }
    static DateTime LastFlush = DateTime.MinValue;
    static Dictionary<string, object> Row(params object[] values)
    {
        var result = new Dictionary<string, object>();
        for (int i = 0; i < values.Length; i += 2) result[(string)values[i]] = values[i + 1];
        return result;
    }
    static void Emit(object value) { Console.WriteLine(Json.Serialize(value)); Console.Out.Flush(); }

    static void Parse(string line,bool initialReplay=false)
    {
        if (line.IndexOf("nightreign", StringComparison.OrdinalIgnoreCase) < 0) return;
        GameIpcSeen=true;
        if (line.Contains("LeaveLobby")) { if(!initialReplay){Candidates.Clear(); LobbyCandidates.Clear(); AuthOrder.Clear(); AuthSequence=0;} return; }
        if (line.Contains("Lobby")) {
            foreach (Match lobby in Regex.Matches(line, @"(?<!\d)\d{17,18}(?!\d)")) {
                ulong number; if (UInt64.TryParse(lobby.Value, out number)) AddLobby(number);
            }
            foreach (Match lobby in Regex.Matches(line, @"\[(?:L|Lobby|Chat):(\d+):(\d+)(?::(\d+))?\]")) {
                uint universe, lobbyAccount, instance;
                if (UInt32.TryParse(lobby.Groups[1].Value, out universe) && universe == 1 &&
                    UInt32.TryParse(lobby.Groups[2].Value, out lobbyAccount)) {
                    if (UInt32.TryParse(lobby.Groups[3].Value, out instance))
                        AddLobby((1UL << 56) | (8UL << 52) | ((ulong)instance << 32) | lobbyAccount);
                    else {
                        AddLobby((1UL << 56) | (8UL << 52) | (0x60000UL << 32) | lobbyAccount);
                        AddLobby((1UL << 56) | (8UL << 52) | (0x40000UL << 32) | lobbyAccount);
                    }
                }
            }
        }
        bool begin = line.Contains("BeginAuthSession");
        if (!begin && !line.Contains("EndAuthSession")) return;
        Match match = Pattern.Match(line);
        uint account;
        if (!match.Success || !UInt32.TryParse(match.Groups[1].Value, out account) || account == 0) return;
        if (begin) {
            ulong id = BaseId + account;
            Candidates.Add(id);
            if (!AuthOrder.ContainsKey(id)) AuthOrder[id] = ++AuthSequence;
        } else {
            ulong id = BaseId + account;
            Candidates.Remove(id);
            AuthOrder.Remove(id);
        }
    }
    static void AddLobby(ulong value) {
        if ((value >> 56) != 1 || ((value >> 52) & 15) != 8 || (((value >> 32) & 0xfffff) & 0x40000) == 0) return;
        if (LobbyCandidates.Contains(value)) LobbyCandidates.Remove(value);
        LobbyCandidates.Add(value);
        if (LobbyCandidates.Count > 12) LobbyCandidates.RemoveAt(0);
    }
    static List<object> ReadLobbies(ulong own) {
        var result = new List<object>();
        foreach (ulong value in LobbyCandidates.ToArray().Reverse()) {
            var lobby = new CSteamID(value);
            int count = SteamMatchmaking.GetNumLobbyMembers(lobby);
            if (count < 1 || count > 3) continue;
            var people = new List<object>(); var ids = new HashSet<ulong>();
            for (int i = 0; i < count; i++) {
                var id = SteamMatchmaking.GetLobbyMemberByIndex(lobby, i); ulong number = (ulong)id;
                if (number <= BaseId || number >= BaseId + 0x100000000UL || !ids.Add(number)) continue;
                long authOrder; AuthOrder.TryGetValue(number, out authOrder);
                people.Add(Row("enumerationIndexNotRoster", i, "steamId", number.ToString(),
                               "steamName", SteamFriends.GetFriendPersonaName(id), "authOrder", authOrder));
            }
            if (ids.Count != count || !ids.Contains(own)) continue;
            foreach (ulong id in ids) if (id != own) Candidates.Add(id);
            result.Add(Row("lobbyId", value.ToString(), "memberCount", count, "members", people,
                           "observedAt", DateTimeOffset.Now.ToString("o"), "source",value==MatchedLobby?"match_accept_response":"game_steam_lobby_calls"));
        }
        return result;
    }
    static void ReadLog(string path,bool initialReplay=false)
    {
        using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        {
            if (file.Length < Position) { Position = 0; Partial = ""; }
            if (file.Length - Position > 16 * 1024 * 1024) {
                Position = file.Length - 16 * 1024 * 1024;
                Partial = "";
                // Beginning may be in a partial line; discard it.
                file.Position = Position;
                while (file.Position < file.Length && file.ReadByte() != 10) { }
                Position = file.Position;
            }
            file.Position = Position;
            var bytes = new byte[(int)Math.Min(file.Length - Position, 16 * 1024 * 1024)];
            int offset = 0, read;
            while (offset < bytes.Length && (read = file.Read(bytes, offset, bytes.Length - offset)) > 0) offset += read;
            Position = file.Position;
            string[] lines = (Partial + Encoding.UTF8.GetString(bytes, 0, offset)).Split('\n');
            for (int i = 0; i < lines.Length - 1; i++) Parse(lines[i],initialReplay);
            Partial = lines[lines.Length - 1];
            if (Partial.Length > 65536) Partial = "";
        }
    }
    // Steam rotates console_log.txt after about 5 MB. Keep the filter this
    // process applied and look in the previous file too, so a rotation does
    // not make the bridge report logging as off and stop slot capture.
    static string AppliedFilter = "";
    static DateTime AppliedFilterStarted = DateTime.MaxValue;
    static string ReadConsoleFilter(string path,DateTime? since,out bool found)
    {
        found=false;
        try {
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) {
                file.Position = Math.Max(0, file.Length - 16 * 1024 * 1024);
                using (var reader = new StreamReader(file)) {
                    string[] lines = reader.ReadToEnd().Split('\n');
                    for (int i = lines.Length - 1; i >= 0; i--) {
                        if (lines[i].Contains("IPC logging has been stopped")) { found=true; return ""; }
                        Match match = Regex.Match(lines[i], @"Started IPC logging for ([A-Za-z0-9_,]+)\.");
                        if (!match.Success) continue;
                        found=true;
                        DateTime time;
                        if(since.HasValue&&lines[i].Length>20&&DateTime.TryParseExact(lines[i].Substring(1,19),"yyyy-MM-dd HH:mm:ss",CultureInfo.InvariantCulture,DateTimeStyles.None,out time)&&time.AddSeconds(1)<since.Value)return "";
                        return match.Groups[1].Value;
                    }
                }
            }
        } catch (IOException) { }
        return "";
    }
    static string CurrentFilter(string steam,DateTime? since=null)
    {
        string logs=Path.Combine(steam,"logs");
        bool found;
        string filter=ReadConsoleFilter(Path.Combine(logs,"console_log.txt"),since,out found);
        if(found)return filter;
        return ReadConsoleFilter(Path.Combine(logs,"console_log.previous.txt"),since,out found);
    }
    static string EffectiveFilter(string steam)
    {
        var started=SteamStarted();
        if(started==DateTime.MaxValue)return "";
        if(AppliedFilter.Length>0&&AppliedFilterStarted==started)return AppliedFilter;
        return CurrentFilter(steam,started);
    }
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool GetLastInputInfo(ref InputInfo info);
    struct InputInfo {public uint size,tick;}
    static uint LastInput(){
        var info=new InputInfo{size=8};
        return GetLastInputInfo(ref info)?info.tick:0;
    }
    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
    static extern bool QueryFullProcessImageName(IntPtr process,int flags,StringBuilder path,ref int length);
    static string ImageName(IntPtr handle){
        int length=1024;var path=new StringBuilder(length);
        return QueryFullProcessImageName(handle,0,path,ref length)?Path.GetFileName(path.ToString()).ToLowerInvariant():"";
    }
    static bool SteamWindow(IntPtr window) {
        uint pid;
        if(window==IntPtr.Zero||GetWindowThreadProcessId(window,out pid)==0)return false;
        var handle=OpenProcess(0x1000,false,(int)pid);
        if(handle==IntPtr.Zero)return false;
        try {
            string name=ImageName(handle);
            return name=="steam.exe"||name=="steamwebhelper.exe";
        } finally {CloseHandle(handle);}
    }
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    static extern bool GetProcessTimes(IntPtr process,out long created,out long exited,out long kernel,out long user);
    static DateTime SteamStarted() {
        var steamIds=ProcessIds("steam.exe");
        using(var key=Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam\ActiveProcess")){
            int pid;
            if(key!=null&&Int32.TryParse(Convert.ToString(key.GetValue("pid",0)),out pid)&&pid>0&&!steamIds.Contains(pid))steamIds.Insert(0,pid);
        }
        foreach(int id in steamIds){
            IntPtr handle=OpenProcess(0x1000,false,id);
            if(handle==IntPtr.Zero)continue;
            try{
                long created,exited,kernel,user;
                if(ImageName(handle)=="steam.exe"&&GetProcessTimes(handle,out created,out exited,out kernel,out user))return DateTime.FromFileTime(created);
            }finally{CloseHandle(handle);}
        }
        return DateTime.MaxValue;
    }
    static bool NeedsFilter(string active,string requested) {
        return requested.Split(',').Except(active.Split(',')).Any();
    }
    static void EnsureFilter(string steam,string requested) {
        try {
            if(!Regex.IsMatch(requested,@"^[A-Za-z0-9_,]+$"))return;
            var started=SteamStarted();
            if(started==DateTime.MaxValue)return;
            string active=CurrentFilter(steam,started);
            if(!NeedsFilter(active,requested)){AppliedFilter=active;AppliedFilterStarted=started;return;}
            string executable=Path.Combine(steam,"steam.exe");
            if(!File.Exists(executable))return;
            string merged=string.Join(",",active.Split(',').Concat(requested.Split(',')).Where(x=>x.Length>0).Distinct());
            var start=new ProcessStartInfo(executable,"-silent +log_ipc "+merged){
                UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden
            };
            var previous=GetForegroundWindow();
            uint input=LastInput();
            bool watch=input!=0&&previous!=IntPtr.Zero&&!SteamWindow(previous);
            using(var child=Process.Start(start)) {
                // Only undo focus taken by our Steam command, never a user switch.
                for(int i=0;i<40;i++){
                    Thread.Sleep(30);
                    if(!watch)continue;
                    if(input!=LastInput()){watch=false;continue;}
                    var now=GetForegroundWindow();
                    if(now==previous||now==IntPtr.Zero)continue;
                    if(SteamWindow(now)&&IsWindowVisible(previous)&&!IsIconic(previous)
                        &&GetForegroundWindow()==now&&input==LastInput())SetForegroundWindow(previous);
                    watch=false;
                }
            }
            AppliedFilter=merged;AppliedFilterStarted=started;
        } catch(Exception){}
    }
    static void RegisterLobbyHooks() {
        LobbyHooks.Add(Callback<LobbyEnter_t>.Create(delegate(LobbyEnter_t e) { AddLobby(e.m_ulSteamIDLobby); }));
        LobbyHooks.Add(Callback<LobbyCreated_t>.Create(delegate(LobbyCreated_t e) { AddLobby(e.m_ulSteamIDLobby); }));
        LobbyHooks.Add(Callback<LobbyChatUpdate_t>.Create(delegate(LobbyChatUpdate_t e) { AddLobby(e.m_ulSteamIDLobby); }));
    }
    static void Shutdown() {
        foreach (var hook in LobbyHooks) hook.Dispose();
        LobbyHooks.Clear(); try { SteamP2PInfo.ETWPingMonitor.Stop(); } catch (Exception) { } OldEndpoints.Clear(); SteamSamples.Clear(); SteamAPI.Shutdown();
    }
    static Dictionary<string, object> Peer(ulong value)
    {
        var id = new CSteamID(value);
        var identity = new SteamNetworkingIdentity(); identity.SetSteamID(id);
        SteamNetConnectionInfo_t info;
        SteamNetConnectionRealTimeStatus_t realtime;
        var state = SteamNetworkingMessages.GetSessionConnectionInfo(ref identity, out info, out realtime);
        bool current = state == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connecting
                       || state == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connected;
        P2PSessionState_t old;
        bool oldActive=SteamNetworking.GetP2PSessionState(id,out old) && old.m_eP2PSessionError==0 && (old.m_bConnecting!=0 || old.m_bConnectionActive!=0);
        if (!current && !oldActive) return null;
        uint ip=oldActive?old.m_nRemoteIP:0;ushort port=oldActive?old.m_nRemotePort:(ushort)0;
        string endpointSource=oldActive?"SteamNetworking":"none";
        if(ip==0 && current && info.m_addrRemote.IsIPv4() && !info.m_addrRemote.IsFakeIP()) {
            ip=info.m_addrRemote.GetIPv4();port=info.m_addrRemote.m_port;endpointSource="SteamNetworkingMessages";
        }
        double etwPing=-1,etwJitter=-1,etwAge=-1;int etwSamples=0;
        string etwNote="无可用IPv4端点";
        if(ip!=0 && port!=0) {
            byte[] bytes=BitConverter.GetBytes(ip).Reverse().ToArray();
            ulong netId=(ulong)port << 32 | BitConverter.ToUInt32(bytes,0);ulong previous;
            if (!OldEndpoints.TryGetValue(value,out previous) || previous!=netId) {
                if(previous!=0)SteamP2PInfo.ETWPingMonitor.Unregister(previous);
                SteamP2PInfo.ETWPingMonitor.Register(netId);OldEndpoints[value]=netId;
            }
            SteamP2PInfo.ETWPingMonitor.EnsureRunning();
            etwPing=SteamP2PInfo.ETWPingMonitor.GetPing(netId);etwJitter=SteamP2PInfo.ETWPingMonitor.GetJitter(netId);
            etwSamples=SteamP2PInfo.ETWPingMonitor.GetSampleCount(netId);etwAge=SteamP2PInfo.ETWPingMonitor.GetAgeSeconds(netId);
            etwNote=!SteamP2PInfo.ETWPingMonitor.Running?("ETW不可用："+(SteamP2PInfo.ETWPingMonitor.LastError??"需管理员权限或启动失败")):etwSamples==0?"等待原版STUN样本":etwSamples<10?"ETW样本不足10条":"ok";
        }
        double steamPing=current?realtime.m_nPing:-1,steamJitter=-1;int steamCount=0;
        if(steamPing>=0) {
            Queue<double> samples;if(!SteamSamples.TryGetValue(value,out samples)){samples=new Queue<double>();SteamSamples[value]=samples;}
            samples.Enqueue(steamPing);while(samples.Count>10)samples.Dequeue();steamCount=samples.Count;
            if(steamCount>=10){double mean=samples.Average();steamJitter=Math.Sqrt(samples.Sum(x=>(x-mean)*(x-mean))/samples.Count);}
        } else SteamSamples.Remove(value);
        return Row("steamId",value.ToString(),"steamName",SteamFriends.GetFriendPersonaName(id),"connectionVerified",true,
                   "connectionState",current?state.ToString():"oldApiActive","steamPing",steamPing>=0?(object)steamPing:null,
                   "steamJitter",steamJitter>=0?(object)steamJitter:null,"steamSamples",steamCount,"steamNote",steamPing>=0?"ok":current?"Steam未给出Ping":"Steam新接口不可用",
                   "etwPing",etwPing>=0?(object)etwPing:null,"etwJitter",etwJitter>=0?(object)etwJitter:null,"etwSamples",etwSamples,
                   "etwAgeSeconds",etwAge>=0?(object)etwAge:null,"etwNote",etwNote,"endpointSource",endpointSource,"sampleWindow",10,
                   "ping",steamPing>=0?(object)steamPing:etwPing>=0?(object)etwPing:null,"pingSource",steamPing>=0?"Steam":"ETW",
                   "jitter",etwJitter>=0?(object)etwJitter:null,"connectionQuality",current?(realtime.m_flConnectionQualityLocal>=0?(object)realtime.m_flConnectionQualityLocal:null):(etwJitter>=0?(object)(1d/(.01d*etwJitter+1d)):null),
                   "qualitySource",current?"Steam":"ETW抖动换算","connectionUserData",current?(object)info.m_nUserData:null);
    }

    static bool FilterRotationTest()
    {
        string root=Path.Combine(Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName),"nea-filter-"+Guid.NewGuid().ToString("N"));
        try {
            string logs=Path.Combine(root,"logs");Directory.CreateDirectory(logs);
            File.WriteAllText(Path.Combine(logs,"console_log.previous.txt"),
                "[2026-12-15 18:09:18] Started IPC logging for BeginAuthSession,ReadP2PPacket,SendP2PPacket.\r\n");
            File.WriteAllText(Path.Combine(logs,"console_log.txt"),"[2026-12-15 18:14:25] unrelated output\r\n");
            string first=CurrentFilter(root);
            if(first!="BeginAuthSession,ReadP2PPacket,SendP2PPacket")return false;
            File.AppendAllText(Path.Combine(logs,"console_log.txt"),"[2026-12-15 18:14:26] IPC logging has been stopped\r\n");
            string second=CurrentFilter(root);
            return second=="";
        } catch(Exception) { return false; }
        finally { try { Directory.Delete(root,true); } catch(Exception) { } }
    }
    static bool Test()
    {
        if (!ProcessIds(Path.GetFileName(Process.GetCurrentProcess().MainModule.FileName)).Contains(Process.GetCurrentProcess().Id)) return false;
        var requested = Filter.Split(',');
        if (!requested.Contains("ReadP2PPacket") || !requested.Contains("SendP2PPacket")) return false;
        Candidates.Clear(); Parse("other.exe BeginAuthSession [U:1:3]");
        string checkedSid;
        if(!ValidProfile(Row("action","profile","steamId","76561198000000001","gamePid",123),123,out checkedSid))return false;
        if(ValidProfile(Row("action","profile","steamId","76561198000000001","gamePid",124),123,out checkedSid))return false;
        if(ValidProfile(Row("action","profile","steamId","https://invalid","gamePid",123),123,out checkedSid))return false;
        Parse("nightreign.exe BeginAuthSession [U:1:1]"); Parse("nightreign.exe BeginAuthSession [U:1:2]");
        bool order = AuthOrder[BaseId + 1] == 1 && AuthOrder[BaseId + 2] == 2;
        Parse("nightreign.exe EndAuthSession [U:1:1]");
        bool ok = Candidates.SetEquals(new ulong[] { BaseId + 2 }) && order;
        Parse("nightreign.exe LeaveLobby");
        if (!ok || Candidates.Count != 0 || AuthOrder.Count != 0) return false;
        Parse("nightreign.exe GetNumLobbyMembers( 109775242142295585 )");
        if (!LobbyCandidates.Contains(109775242142295585UL)) return false;
        LobbyCandidates.Clear();
        uint low = (uint)(109775242142295585UL & 0xffffffff);
        Parse("nightreign.exe GetLobbyMemberByIndex( [L:1:" + low.ToString() + "], 0 )");
        if(!FilterRotationTest())return false;
        return LobbyCandidates.Contains(109775242142295585UL);
    }
    public static int Main(string[] args)
    {
        Console.InputEncoding = new UTF8Encoding(false);
        Console.OutputEncoding = new UTF8Encoding(false);
        if(args.Length==1&&args[0]=="--logging-check"){
            using(var reg=Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam")){
                if(reg==null)return 2;
                string current=CurrentFilter(Convert.ToString(reg.GetValue("SteamPath","")),SteamStarted());
            Console.WriteLine("Steam start: "+SteamStarted()+"; active length: "+current.Length);Console.WriteLine(NeedsFilter(current,Filter)?"needs update":"reuse");return 0;
            }
        }
        if(args.Length==1 && args[0]=="--process-check") {Emit(Row("gameProcessIds",ProcessIds("nightreign.exe")));return 0;}
        if(args.Length==1 && args[0]=="--steam-check") {Emit(Row("steamRunning",SteamAPI.IsSteamRunning()));return 0;}
        if(args.Length==2 && args[0]=="--inventory-check") {Emit(Row("gamePid",SavedGamePid(args[1])));return 0;}
        if (args.Length == 1 && args[0] == "--self-test") { bool ok = Test(); Console.WriteLine(ok ? "PASS" : "FAIL"); return ok ? 0 : 1; }
        if (args.Length==2 && args[0]=="--cleanup-etw") {
            int target;if(!Int32.TryParse(args[1],out target)||target<=0)return 2;
            try {
                string name="NightreignAssistant-"+target;
                if(Microsoft.Diagnostics.Tracing.Session.TraceEventSession.GetActiveSessionNames().Contains(name))
                    using(var trace=new Microsoft.Diagnostics.Tracing.Session.TraceEventSession(name,Microsoft.Diagnostics.Tracing.Session.TraceEventSessionOptions.Attach))trace.Stop();
            } catch(Exception) { return 3; }
            return 0;
        }
        if(args.Length==1 && args[0]=="--trace-self-test") {
            try { SteamP2PInfo.ETWPingMonitor.VerifyDependencies(); } catch(Exception error) { Console.Error.WriteLine("ETW reader dependency failed: "+SteamP2PInfo.ETWPingMonitor.ErrorText(error));return 4; }
            Console.WriteLine("TraceEvent packet-reader PASS; "+typeof(Microsoft.Diagnostics.Tracing.Session.TraceEventSession).Assembly.GetName().Version+"; elevated="+Microsoft.Diagnostics.Tracing.Session.TraceEventSession.IsElevated());return 0;
        }
        IntPtr parent = IntPtr.Zero;
        string inventoryFile=null,teamSessionFile=null;
        for(int arg=0;arg<args.Length;arg+=2) {
            if(arg+1>=args.Length)return 2;
            if(args[arg]=="--parent-pid") {
                int parentId;if(!Int32.TryParse(args[arg+1],out parentId))return 2;
                parent=OpenProcess(0x00100000,false,parentId);
            } else if(args[arg]=="--game-pid-file")inventoryFile=args[arg+1];
            else if(args[arg]=="--team-session-file")teamSessionFile=args[arg+1];
            else return 2;
        }
        var input=new Thread(delegate(){
            try{string line;while((line=Console.ReadLine())!=null){
                if(line.Length>1024)continue;
                try{var cmd=new JavaScriptSerializer().DeserializeObject(line.TrimStart('\uFEFF')) as Dictionary<string,object>;if(cmd!=null&&OverlayCommands.Count<16){OverlayCommands.Enqueue(cmd);CommandReady.Set();}}catch(ArgumentException){}
            }}catch(IOException){}
        });input.IsBackground=true;input.Start();
        string steam;
        using (var key = Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam")) {
            steam = key == null ? "" : Convert.ToString(key.GetValue("SteamPath", ""));
        }
        if (String.IsNullOrEmpty(steam)) { Emit(Row("state", "error", "error", "找不到Steam安装目录")); return 2; }
        EnsureFilter(steam,Filter);
        string log = Path.Combine(steam, "logs/ipc_SteamClient.log");
        int pid = 0; bool initialized = false;
        try {
            while (true) {
                if (parent != IntPtr.Zero && WaitForSingleObject(parent, 0) == 0) return 0;
                try {
                    int nextPid;
                    if(inventoryFile!=null)nextPid=SavedGamePid(inventoryFile);
                    else {var games=ProcessIds("nightreign.exe");nextPid=games.Count==1?games[0]:0;}
                    if (nextPid != pid) {
                        if (initialized) Shutdown();
                        initialized = false; pid = nextPid; Candidates.Clear(); LobbyCandidates.Clear(); Position = 0; Partial = "";GameIpcSeen=false;MatchedLobby=0;AuthOrder.Clear();AuthSequence=0;InitialReplay=true;
                    }
                    if (pid == 0) { Emit(Row("state", "waiting_game", "peers", new object[0])); Thread.Sleep(2000); continue; }
                    if (!initialized) {
                        Environment.SetEnvironmentVariable("SteamAppId", "2622380");
                        if (!SteamAPI.Init()) throw new InvalidOperationException("Steam接口初始化失败，等待Steam登录及游戏启动");
                        initialized = true; RegisterLobbyHooks();
                    }
                    SteamAPI.RunCallbacks();
                    OpenRequestedProfiles(pid);
                    // Original P2P uses this rejected, empty, zero-clan call to flush
                    // its filtered IPC log. It has no valid recipient/player.
                    // Skip if another tool has already kept the log fresh.
                    if ((!File.Exists(log) || DateTime.UtcNow - File.GetLastWriteTimeUtc(log) > TimeSpan.FromSeconds(1.5))
                        && DateTime.UtcNow - LastFlush > TimeSpan.FromSeconds(1.5)) {
                        SteamFriends.SendClanChatMessage(new CSteamID(0), ""); LastFlush = DateTime.UtcNow;
                    }
                    try { ReadLog(log,InitialReplay); InitialReplay=false; } catch (FileNotFoundException) { }
                    ulong own = (ulong)SteamUser.GetSteamID();
                    RestorePeerCandidates(inventoryFile,pid,own);
                    ReadMatchedLobby(teamSessionFile,pid);
                    if(MatchedLobby==0) {
                        FriendGameInfo_t game;
                        if(SteamFriends.GetFriendGamePlayed(new CSteamID(own),out game))AddLobby((ulong)game.m_steamIDLobby);
                    }
                    var lobbies = ReadLobbies(own);
                    var peers = new List<Dictionary<string, object>>();
                    foreach (ulong value in Candidates.Where(x => x != own).ToArray()) {
                        try { var row = Peer(value); if (row != null) peers.Add(row); } catch (Exception) { }
                    }
                    var lobbyPeers = new List<Dictionary<string, object>>();
                    var seenLobbyPeers = new HashSet<string>(peers.Select(p => (string)p["steamId"]));
                    foreach (var rawLobby in lobbies) {
                        var lobby = rawLobby as Dictionary<string, object>;
                        if (lobby == null || !lobby.ContainsKey("members")) continue;
                        var members = lobby["members"] as List<object>;
                        if (members == null) continue;
                        foreach (var rawMember in members) {
                            var member = rawMember as Dictionary<string, object>;
                            if (member == null || !member.ContainsKey("steamId")) continue;
                            string sid = Convert.ToString(member["steamId"]);
                            if (String.IsNullOrEmpty(sid) || sid == own.ToString() || !seenLobbyPeers.Add(sid)) continue;
                            lobbyPeers.Add(Row("steamId", sid,
                                               "steamName", Convert.ToString(member["steamName"]),
                                               "connectionVerified", false, "preGame", true,
                                               "lobbyId", Convert.ToString(lobby["lobbyId"]),
                                               "enumerationIndexNotRoster", member["enumerationIndexNotRoster"]));
                        }
                    }
                    SavePeerCandidates(inventoryFile,pid,own,peers);
                    foreach (ulong gone in OldEndpoints.Keys.Where(x=>!peers.Any(p=>(string)p["steamId"]==x.ToString())).ToArray()) {
                        SteamP2PInfo.ETWPingMonitor.Unregister(OldEndpoints[gone]);OldEndpoints.Remove(gone);SteamSamples.Remove(gone);
                    }
                    foreach(ulong gone in SteamSamples.Keys.Where(x=>!peers.Any(p=>(string)p["steamId"]==x.ToString())).ToArray())SteamSamples.Remove(gone);
                    if (OldEndpoints.Count==0) { try { SteamP2PInfo.ETWPingMonitor.Stop(); } catch (Exception) { } }
                    string liveFilter=EffectiveFilter(steam);
                    Emit(Row("state", "connected", "gamePid", pid, "ownSteamId", own.ToString(),
                             "observedAt", DateTimeOffset.Now.ToString("o"), "loggingEnabled", liveFilter.Length > 0,
                             "gameIpcSeen",GameIpcSeen,
                             "matchedLobbyId",MatchedLobby.ToString(),
                             "rosterLoggingEnabled",Filter.Split(',').All(new HashSet<string>(liveFilter.Split(',')).Contains),
                             "peers", peers, "lobbyPeers", lobbyPeers, "lobbies", lobbies, "rosterMappingVerified", false,
                             "candidateCount", Candidates.Count, "logPath", log, "logPosition", Position,
                             "activeFilter", liveFilter));
                } catch (Exception exc) {
                    Emit(Row("state", "error", "gamePid", pid, "error", exc.Message, "peers", new object[0]));
                    // A failed native init is retried in a fresh helper process,
                    // rather than calling Init again in a partially initialized client.
                    if(!initialized&&pid!=0)return 3;
                }
                CommandReady.WaitOne(1000);
            }
        } finally { if (initialized) Shutdown(); if (parent != IntPtr.Zero) CloseHandle(parent); }
    }
}
