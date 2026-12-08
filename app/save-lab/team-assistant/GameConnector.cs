using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;
using System.Web.Script.Serialization;
[assembly: AssemblyTitle("黑夜君临 · 出击档案－游戏连接")]
[assembly: AssemblyDescription("读取队伍与战果的Steam账号信息；启动需要管理员权限的连接组件")]
[assembly: AssemblyProduct("黑夜君临 · 出击档案")]
[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]
internal static class GameConnector {
    private static string Quote(string value) {
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }
    [STAThread] private static int Main(string[] args) {
        if (args.Length==1 && args[0]=="--self-test") return 0;
        try {
            var options=new Dictionary<string,string>();
            for(int i=0;i<args.Length;i+=2) {
                if(i+1>=args.Length || options.ContainsKey(args[i]))return 2;
                options.Add(args[i],args[i+1]);
            }
            if(!options.ContainsKey("--python") || !options.ContainsKey("--mode"))return 2;
            if(options.Count==4 && !options.ContainsKey("--context"))return 2;
            string python=Path.GetFullPath(options["--python"]);
            if(!File.Exists(python) || !String.Equals(Path.GetFileName(python),"pythonw.exe",StringComparison.OrdinalIgnoreCase))return 2;
            string app=Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,".."));
            string script,arguments;
            if(options["--mode"]=="listener") {
                if((options.Count!=3 && options.Count!=4) || !options.ContainsKey("--request") || !File.Exists(options["--request"]))return 2;
                script=Path.GetFullPath(Path.Combine(app,"../manual-steam-collector/listener.py"));
                arguments=Quote(script)+" --request "+Quote(Path.GetFullPath(options["--request"]));
            } else if(options["--mode"]=="assistant") {
                int parent;
                if((options.Count!=3 && options.Count!=4) || !options.ContainsKey("--parent-pid") || !Int32.TryParse(options["--parent-pid"],out parent) || parent<=0)return 2;
                script=Path.Combine(app,"assistant.py");arguments=Quote(script)+" --restart-after-pid "+parent;
            } else return 2;
            if(!File.Exists(script))return 3;
            if(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 5;
            var start=new ProcessStartInfo(python,arguments) {UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Path.GetDirectoryName(script)};
            if(options.ContainsKey("--context")) {
                string context=Path.GetFullPath(options["--context"]);
                if(new FileInfo(context).Length>128*1024)return 2;
                try {
                    var values=new JavaScriptSerializer().Deserialize<Dictionary<string,Dictionary<string,string>>>(File.ReadAllText(context,Encoding.UTF8));
                    if(values==null || !values.ContainsKey("environment"))return 2;
                    var remove=new List<string>();foreach(string key in start.EnvironmentVariables.Keys)if(key.StartsWith("NIGHTREIGN_"))remove.Add(key);
                    foreach(string key in remove)start.EnvironmentVariables.Remove(key);
                    foreach(var pair in values["environment"]) {
                        if(!pair.Key.StartsWith("NIGHTREIGN_") || pair.Value==null || pair.Key.Length>200 || pair.Value.Length>20000)return 2;
                        start.EnvironmentVariables[pair.Key]=pair.Value;
                    }
                } finally {File.Delete(context);}
            }
            using(var child=Process.Start(start)){child.WaitForExit();return child.ExitCode;}
        } catch(Exception error) {
            MessageBox.Show(error.Message,"黑夜君临 · 出击档案－游戏连接",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;
        }
    }
}
