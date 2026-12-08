using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Reflection;
using System.Text;
using System.Web.Script.Serialization;
using Microsoft.Diagnostics.Tracing;
[assembly: AssemblyTitle("黑夜君临战斗记录－Steam账号响应读取")]
[assembly: AssemblyProduct("黑夜君临战斗记录")]
[assembly: AssemblyVersion("0.1.0.0")]
internal static class ResultResponseReader {
    static readonly Guid Provider=new Guid("50b3e73c-9370-461d-bb9f-26f32d68887d");
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer {MaxJsonLength=32*1024*1024};
    static double Unix(DateTime time){return (time.ToUniversalTime()-new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc)).TotalSeconds;}
    static object Part(byte[] bytes,DateTime time) {
        if(bytes==null || bytes.Length<24)throw new ArgumentException("WebIO response header is incomplete");
        uint length=BitConverter.ToUInt32(bytes,20);
        if(length>16*1024*1024 || bytes.Length!=24+(long)length)throw new ArgumentException("WebIO response length mismatch");
        return new {requestId=BitConverter.ToUInt64(bytes,0).ToString(),dataChunks=BitConverter.ToUInt64(bytes,8).ToString(),index=BitConverter.ToUInt32(bytes,16),length=length,dataBase64=Convert.ToBase64String(bytes,24,(int)length),time=time.ToUniversalTime().ToString("o"),eventAt=Unix(time),readerAt=Unix(DateTime.UtcNow)};
    }
    static void Emit(object value){Console.WriteLine(Json.Serialize(value));Console.Out.Flush();}
    static int Main(string[] args) {
        Console.OutputEncoding=new UTF8Encoding(false);
        if(args.Length==1 && args[0]=="--self-test") {
            byte[] bytes=new byte[27];BitConverter.GetBytes((UInt64)123).CopyTo(bytes,0);BitConverter.GetBytes((UInt32)3).CopyTo(bytes,20);bytes[24]=1;bytes[25]=2;bytes[26]=3;
            string value=Json.Serialize(Part(bytes,DateTime.UtcNow));if(!value.Contains("AQID"))return 4;
            Emit(new {kind="self-test",ok=true});return 0;
        }
        if(args.Length!=4 || (args[0]!="--session" && args[0]!="--file") || args[2]!="--pid")return 2;
        int pid;if(!Int32.TryParse(args[3],out pid) || pid<=0 || args[0]=="--session" && !args[1].StartsWith("NRSteamResult-"))return 2;
        try {
            using(var source=args[0]=="--file" ? new ETWTraceEventSource(args[1]) : new ETWTraceEventSource(args[1],TraceEventSourceType.Session)) {
                Action<TraceEvent> onEvent=data=>{
                    if(data.ProviderGuid!=Provider || (int)data.ID!=129 || data.ProcessID!=pid)return;
                    try {Emit(Part(data.EventData(),data.TimeStamp));}
                    catch(Exception e){Emit(new {kind="decode-error",error=e.Message});}
                };
                source.Dynamic.All+=onEvent;source.UnhandledEvents+=onEvent;
                Emit(new {kind="ready",pid=pid});source.Process();
            }
            return 0;
        } catch(Exception error){Emit(new {kind="error",error=error.ToString()});return 1;}
    }
}
