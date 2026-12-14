using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;
[assembly:AssemblyTitle("黑夜君临 · 出击档案")]
[assembly:AssemblyProduct("黑夜君临 · 出击档案")]
[assembly:AssemblyVersion("1.1.0.1")]
[assembly:AssemblyFileVersion("1.1.0.1")]
[assembly:AssemblyInformationalVersion("1.1.0-beta.1")]
internal static class Starter {
 [STAThread] static int Main(string[] args) {
  try {
   string visible=AppDomain.CurrentDomain.BaseDirectory;
   string program=Path.Combine(visible,"程序文件");
   string python=Path.Combine(program,"runtime/python/pythonw.exe");
   string script=Path.Combine(program,"launcher.py");
   if(!File.Exists(python)||!File.Exists(script))throw new FileNotFoundException("程序组件不完整，请完整解压整个文件夹，再运行此启动程序。");
   if(args.Length==1&&args[0]=="--self-test")return 0;
   try {
    using(var wake=System.Threading.EventWaitHandle.OpenExisting(@"Local\NEA.MainWindow."+program.ToUpperInvariant().GetHashCode().ToString("X8"))){
     wake.Set();return 0;
    }
   } catch(System.Threading.WaitHandleCannotBeOpenedException){}
   var info=new ProcessStartInfo(python,"\""+script+"\" --assistant") {UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=program};
   info.EnvironmentVariables["NIGHTREIGN_PORTABLE_VISIBLE_ROOT"]=visible;
   info.EnvironmentVariables["NEA_WAKE_EVENT"]=@"Local\NEA.MainWindow."+program.ToUpperInvariant().GetHashCode().ToString("X8");
   Process.Start(info);return 0;
  } catch(Exception error) {MessageBox.Show(error.Message,"出击档案启动失败",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
 }
}
