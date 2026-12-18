using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Runtime.InteropServices;

class ArchiveHost : Form {
 readonly WebView2 web=new WebView2 {Dock=DockStyle.Fill,DefaultBackgroundColor=Color.FromArgb(16,21,28)};
 readonly NotifyIcon tray=new NotifyIcon();
 readonly Uri home;
 readonly EventWaitHandle wake;
 bool exiting,ready,closeToTray=true;
 FormWindowState restore=FormWindowState.Maximized;
 [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr handle);
 [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr handle,int command);
 [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr handle);
 [DllImport("user32.dll")] static extern bool IsIconic(IntPtr handle);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr handle,IntPtr processId);
 [DllImport("user32.dll")] static extern bool AttachThreadInput(uint attach,uint attachTo,bool enable);
 [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
 [DllImport("shell32.dll")] static extern int SetCurrentProcessExplicitAppUserModelID(string id);
 static void Send(string json){Console.WriteLine(json);Console.Out.Flush();}
 bool Trusted(string url){
  Uri u;return Uri.TryCreate(url,UriKind.Absolute,out u)&&u.GetLeftPart(UriPartial.Authority)==home.GetLeftPart(UriPartial.Authority)&&(u.AbsolutePath=="/"||u.AbsolutePath=="/index.html");
 }
 void External(string url){
  Uri u;if(!Uri.TryCreate(url,UriKind.Absolute,out u)||u.Scheme!="https")return;
  if(u.Host=="steamcommunity.com"||u.Host=="www.steamcommunity.com"){
   var id=System.Text.RegularExpressions.Regex.Match(u.AbsolutePath,@"^/profiles/(7656119[0-9]{10})/?$");
   if(id.Success){Send("{\"action\":\"steam\",\"steamId\":\""+id.Groups[1].Value+"\"}");return;}
  }else if(u.Host!="github.com")return;
   try{Process.Start(new ProcessStartInfo(url){UseShellExecute=true});}catch{}
 }
 void Reveal(){
  if(!Visible)Show();
  if(WindowState==FormWindowState.Minimized)WindowState=restore;
  // Windows blocks cross-process focus while the game owns the foreground,
  // leaving only a flashing taskbar button. Share the foreground thread's
  // input state briefly so the restore and activation are accepted.
  IntPtr foreground=GetForegroundWindow();
  uint self=GetCurrentThreadId(),other=foreground==IntPtr.Zero?0:GetWindowThreadProcessId(foreground,IntPtr.Zero);
  bool attached=other!=0&&other!=self&&AttachThreadInput(other,self,true);
  try{
   ShowWindow(Handle,IsIconic(Handle)?9:5); // SW_RESTORE : SW_SHOW
   BringWindowToTop(Handle);SetForegroundWindow(Handle);Activate();
  }finally{if(attached)AttachThreadInput(other,self,false);}
  if(GetForegroundWindow()!=Handle){TopMost=true;TopMost=false;SetForegroundWindow(Handle);}
 }
 void Quit(){Send("{\"action\":\"quit\"}");}
 public ArchiveHost(string url,string eventName){
  home=new Uri(url);
  if(!home.IsLoopback||home.Scheme!="http")throw new ArgumentException();
  wake=new EventWaitHandle(false,EventResetMode.AutoReset,eventName);
  Text="黑夜君临 · 出击档案";Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
  tray.Icon=Icon;tray.Text=Text;tray.MouseClick+=(s,e)=>{if(e.Button==MouseButtons.Left)Reveal();};
  var menu=new ContextMenuStrip();menu.Items.Add("打开出击档案",null,(s,e)=>Reveal());
  menu.Items.Add("显示／隐藏浮窗",null,(s,e)=>Send("{\"action\":\"toggle\"}"));
  menu.Items.Add("退出",null,(s,e)=>Quit());tray.ContextMenuStrip=menu;
  StartPosition=FormStartPosition.CenterScreen;Size=new Size(1360,840);MinimumSize=new Size(960,640);
  BackColor=web.DefaultBackgroundColor;WindowState=restore;Controls.Add(web);
  Resize+=(s,e)=>{if(WindowState!=FormWindowState.Minimized)restore=WindowState;};
  FormClosing+=(s,e)=>{
   if(!exiting&&ready&&e.CloseReason==CloseReason.UserClosing){e.Cancel=true;if(closeToTray)Hide();else Quit();}
  };
  FormClosed+=(s,e)=>{tray.Dispose();wake.Dispose();};
  int parent;
  if(Int32.TryParse(Environment.GetEnvironmentVariable("NEA_HOST_PARENT"),out parent)){
   var owner=Process.GetProcessById(parent);
   new Thread(()=>{owner.WaitForExit();Environment.Exit(0);}){IsBackground=true}.Start();
  }
  Shown+=Init;
 }
 async void Init(object sender,EventArgs args){
  try{
   string folder=Path.Combine(Environment.GetEnvironmentVariable("NIGHTREIGN_PORTABLE_PACKAGE")??Path.GetTempPath(),"data","WebView2");
   try{
    Directory.CreateDirectory(Path.Combine(folder,"EBWebView"));
    using(var probe=new FileStream(Path.Combine(folder,"EBWebView",Path.GetRandomFileName()),FileMode.CreateNew,FileAccess.Write,FileShare.None,32,FileOptions.DeleteOnClose)){probe.WriteByte(0);}
   }catch(Exception){
    folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"NEA","WebView2");
    try{
     Directory.CreateDirectory(Path.Combine(folder,"EBWebView"));
     using(var probe=new FileStream(Path.Combine(folder,"EBWebView",Path.GetRandomFileName()),FileMode.CreateNew,FileAccess.Write,FileShare.None,32,FileOptions.DeleteOnClose)){probe.WriteByte(0);}
    }catch(Exception permEx){
     MessageBox.Show("无法写入运行目录，请将 NEA 完整解压到非系统受保护目录（例如 D:\\NEA\\）后再启动。\n\n详细信息："+permEx.Message,"黑夜君临 · 出击档案",MessageBoxButtons.OK,MessageBoxIcon.Warning);
     throw;
    }
   }
   CoreWebView2Environment env;
   try{
    env=await CoreWebView2Environment.CreateAsync(null,folder,new CoreWebView2EnvironmentOptions("--disk-cache-size=16777216 --disable-gpu --disable-gpu-compositing"));
   }catch(WebView2RuntimeNotFoundException){
    MessageBox.Show("未检测到 Microsoft Edge WebView2 运行时，无法打开独立主窗口。\n请先从微软官网安装 WebView2 Runtime 后重试：\nhttps://developer.microsoft.com/microsoft-edge/webview2/","黑夜君临 · 出击档案",MessageBoxButtons.OK,MessageBoxIcon.Warning);
    throw;
   }

   await web.EnsureCoreWebView2Async(env);
   web.ZoomFactor=0.8;
   var c=web.CoreWebView2;
   c.Settings.AreHostObjectsAllowed=false;c.Settings.IsPasswordAutosaveEnabled=false;c.Settings.IsGeneralAutofillEnabled=false;
   c.NavigationStarting+=(s,e)=>{if(!Trusted(e.Uri)){e.Cancel=true;External(e.Uri);}};
   c.NewWindowRequested+=(s,e)=>{e.Handled=true;External(e.Uri);};
   c.PermissionRequested+=(s,e)=>e.State=CoreWebView2PermissionState.Deny;
   c.WebMessageReceived+=(s,e)=>{
    if(!Trusted(e.Source))return;
    string json=e.WebMessageAsJson;
    if(json.Length<16384)Send(json.Replace("\n","").Replace("\r",""));
   };
   c.ProcessFailed+=(s,e)=>{if(e.ProcessFailedKind==CoreWebView2ProcessFailedKind.BrowserProcessExited){exiting=true;Close();}};
   tray.Visible=true;ready=true;
   bool? previousFocus=null;
   var timer=new System.Windows.Forms.Timer{Interval=150};timer.Tick+=(s,e)=>{
    if(wake.WaitOne(0))Reveal();
    bool active=Visible&&WindowState!=FormWindowState.Minimized&&GetForegroundWindow()==Handle;
    if(active!=previousFocus){previousFocus=active;Send("{\"action\":\"focus\",\"active\":"+(active?"true":"false")+"}");}
   };timer.Start();
   c.Navigate(home.AbsoluteUri);
   var reader=new Thread(Read){IsBackground=true};reader.Start();
  }catch(Exception ex){Console.Error.WriteLine(ex.Message);exiting=true;Close();}
 }
 void Read(){
  try{
   string line;
   while((line=Console.ReadLine())!=null){
    string msg=line;
    BeginInvoke(new Action(()=>{
     if(msg=="exit"){exiting=true;Close();return;}
     if(msg=="show"){Reveal();return;}
     if(msg=="tray"||msg=="quitOnClose"){closeToTray=msg=="tray";return;}
     if(Trusted(web.Source.AbsoluteUri))web.CoreWebView2.PostWebMessageAsJson(msg);
    }));
    if(msg=="exit")return;
   }
  }catch{}
  Environment.Exit(0);
 }
 [STAThread] static void Main(string[] args){
  Console.SetIn(new StreamReader(Console.OpenStandardInput(),Encoding.UTF8));Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});Console.SetError(new StreamWriter(Console.OpenStandardError(),new UTF8Encoding(false)){AutoFlush=true});
  SetProcessDPIAware();SetCurrentProcessExplicitAppUserModelID("NEA.ExpeditionArchive.Desktop");
  Application.EnableVisualStyles();
  try{Application.Run(new ArchiveHost(args[0],args[1]));}catch(Exception e){Console.Error.WriteLine(e.Message);}
 }
}
