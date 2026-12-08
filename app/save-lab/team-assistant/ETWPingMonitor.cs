// Adapted from SteamP2PInfo, MIT; William Tremblay / HiKi. See licenses/SteamP2PInfo.
﻿using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading;

using System.Net;
using Microsoft.Diagnostics.Tracing.Parsers;
using Microsoft.Diagnostics.Tracing.Parsers.Kernel;
using Microsoft.Diagnostics.Tracing.Session;

namespace SteamP2PInfo
{
    public static class ETWPingMonitor
    {
        public const int N_SAMPLES = 10;

        private class PingInfo
        {
            public double tFirstSend = -1; // Timestamp of first sent STUN packet
            public double tStunSent = -1; // Timestamp of last sent STUN packet
            public double tLastStunRecv = -1; // Timestamp of last recv STUN packet
            public double ping = -1; // Current ping

            public double avgPing = 0; // average ping over last N_SAMPLES
            public double jitter = 0; // jitter (stdev of ping) over last N_SAMPLES
            public double[] pingSamples;

            public DateTime lastSampleUtc = DateTime.MinValue;
            public int cnt = 0; // Number of ping packets which came back
            public int stunSentCnt = 0; // Number of STUN packets sent
            public int stunLateCnt = 0; // Number sent after the previous one had not been recieved

            public PingInfo()
            {
                pingSamples = new double[N_SAMPLES];
            }
        }

        private static TraceEventSession kernelSession;
        private static Thread eventThread;
        public static bool Running { get; private set; }
        public static string LastError { get; private set; }
        private static DateTime lastFailureUtc = DateTime.MinValue;
        private static Dictionary<ulong, PingInfo> pings;
        private static readonly object lockObj;

        static ETWPingMonitor()
        {
            Running = false;
            lockObj = new object();
            pings = new Dictionary<ulong, PingInfo>();
        }

        /// <summary>
        /// Begin monitoring STUN pings.
        /// </summary>
        public static void VerifyDependencies()
        {
            IntPtr buffer=System.Runtime.InteropServices.Marshal.AllocHGlobal(4);
            try {
                System.Runtime.InteropServices.Marshal.WriteInt32(buffer,12345);
                var type=typeof(TraceEventSession).Assembly.GetType("Microsoft.Diagnostics.Tracing.TraceEventRawReaders",true);
                var method=type.GetMethod("ReadInt32",System.Reflection.BindingFlags.Public|System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Static,null,new Type[]{typeof(IntPtr),typeof(int)},null);
                if(method==null || (int)method.Invoke(null,new object[]{buffer,0})!=12345)throw new InvalidOperationException("ETW reader dependency check failed");
            } finally {System.Runtime.InteropServices.Marshal.FreeHGlobal(buffer);}
        }
        public static string ErrorText(Exception error)
        {
            var wrapped=error as System.Reflection.TargetInvocationException;
            if(wrapped!=null && wrapped.InnerException!=null)error=wrapped.InnerException;
            var missing=error as System.IO.FileNotFoundException;
            return error.GetType().FullName+": "+error.Message+(missing!=null?" ["+missing.FileName+"]":"");
        }

        public static void Start()
        {
            if (Running) return;
            VerifyDependencies();LastError=null;

            if (!(TraceEventSession.IsElevated() ?? false))
            {
                throw new Exception("Program must be run in administrator mode");
            }

            kernelSession = new TraceEventSession("NightreignAssistant-" + System.Diagnostics.Process.GetCurrentProcess().Id);
            kernelSession.EnableKernelProvider(KernelTraceEventParser.Keywords.NetworkTCPIP);
            kernelSession.Source.Kernel.UdpIpSend += Kernel_UdpIpSend;
            kernelSession.Source.Kernel.UdpIpRecv += Kernel_UdpIpRecv;

            Running = true;
            var source=kernelSession.Source;
            eventThread = new Thread(() => { try { source.Process(); } catch (ObjectDisposedException) { } catch(Exception error) { LastError=ErrorText(error);lastFailureUtc=DateTime.UtcNow;Running=false;try{kernelSession.Dispose();}catch(Exception){} } });
            eventThread.IsBackground = true;
            eventThread.Start();
        }

        /// <summary>
        /// Starts the kernel tracing session only when it is actually needed
        /// (i.e. when the first old-API peer registers an endpoint). The session
        /// is expensive (it captures every UDP packet on the system), so it
        /// should not run for games that only use the new API.
        /// </summary>
        public static void EnsureRunning()
        {
            if (Running || DateTime.UtcNow-lastFailureUtc<TimeSpan.FromSeconds(30))
                return;
            try
            {
                Start();
            }
            catch (Exception error)
            {
                LastError=ErrorText(error);lastFailureUtc=DateTime.UtcNow;
                // Keep peer discovery alive even if the optional ETW reader fails.
            }
        }

        /// <summary>
        /// Stop monitoring STUN pings.
        /// </summary>
        public static void Stop()
        {
            if (!Running) return;

            Running = false;
            kernelSession.Stop();
            kernelSession.Dispose();
        }

        /// <summary>
        /// Begin tracking the ping to a remote endpoint. Net ID given by (port << 32) | ipv4.
        /// If netId already is being monitored, will reset average ping.
        /// </summary>
        /// <param name="ip"></param>
        /// <param name="port"></param>
        public static void Register(ulong netId)
        {
            lock (lockObj)
            {
                pings[netId] = new PingInfo();
            }
        }

        /// <summary>
        /// Stop tracking the ping to a remote endpoint. Net ID given by (port << 32) | ipv4.
        /// </summary>
        /// <param name="ip"></param>
        /// <param name="port"></param>
        public static void Unregister(ulong netId)
        {
            lock (lockObj)
            {
                pings.Remove(netId);
            }
        }

        /// <summary>
        /// Get the average ping to the provided endpoint, or -1 if none exists.
        /// Net ID given by (port << 32) | ipv4.
        /// </summary>
        /// <param name="netId"></param>
        /// <returns></returns>
        public static double GetPing(ulong netId)
        {
            lock (lockObj)
            {
                return pings.ContainsKey(netId) ? pings[netId].ping : -1;
            }
        }

        /// <summary>
        /// Get the average ping over N_SAMPLES to the provided endpoint, or -1 if none exists.
        /// Net ID given by (port << 32) | ipv4.
        /// </summary>
        /// <param name="ip"></param>
        /// <returns></returns>
        public static double GetAveragePing(ulong netId)
        {
            lock (lockObj)
            {
                return pings.ContainsKey(netId) ? pings[netId].avgPing : -1;
            }
        }

        /// <summary>
        /// Get the jitter to the provided endpoint, or -1 if none exists.
        /// Net ID given by (port << 32) | ipv4.
        /// </summary>
        /// <param name="ip"></param>
        /// <returns></returns>
        public static double GetJitter(ulong netId)
        {
            lock (lockObj)
            {
                return pings.ContainsKey(netId) && pings[netId].cnt >= N_SAMPLES ? pings[netId].jitter : -1;
            }
        }

        /// <summary>
        /// Get [stun packet sent before reply]/[stun packets sent], as a percentage.
        /// </summary>
        /// <param name="netId"></param>
        /// <returns></returns>
        public static int GetSampleCount(ulong netId) { lock(lockObj) { return pings.ContainsKey(netId)?pings[netId].cnt:0; } }
        public static double GetAgeSeconds(ulong netId) { lock(lockObj) { return pings.ContainsKey(netId) && pings[netId].cnt>0?(DateTime.UtcNow-pings[netId].lastSampleUtc).TotalSeconds:-1; } }

        public static double GetLatePacketRatio(ulong netId)
        {
            lock (lockObj)
            {
                return (pings.ContainsKey(netId) && pings[netId].stunSentCnt > 0) ? pings[netId].stunLateCnt * 100d / pings[netId].stunSentCnt : -1;
            }
        }

        private static void Kernel_UdpIpSend(UdpIpTraceData packet)
        {
            if (packet.size == 56)
            {
                uint ipv4 = BitConverter.ToUInt32(packet.daddr.MapToIPv4().GetAddressBytes(), 0);
                ulong netId = (ulong)packet.dport << 32 | ipv4;

                lock (lockObj)
                {
                    if (pings.ContainsKey(netId))
                    {
                        if (pings[netId].tFirstSend == -1)
                            pings[netId].tFirstSend = packet.TimeStampRelativeMSec;

                        pings[netId].stunSentCnt++;
                        // For the first 10 seconds of connection, some STUN packets may be dropped entirely, which messes with the ping
                        // filter. Assuming late packets were dropped at the beginning helps.
                        if (pings[netId].tStunSent == -1 || packet.TimeStampRelativeMSec - pings[netId].tFirstSend < 10000)
                            pings[netId].tStunSent = packet.TimeStampRelativeMSec;
                        else
                            pings[netId].stunLateCnt++;
                    }
                }
            }
        }

        private static void Kernel_UdpIpRecv(UdpIpTraceData packet)
        {
            if (packet.size == 68)
            {
                uint ipv4 = BitConverter.ToUInt32(packet.saddr.MapToIPv4().GetAddressBytes(), 0);
                ulong netId = (ulong)packet.sport << 32 | ipv4;

                lock (lockObj)
                {
                    if (pings.ContainsKey(netId))
                    {
                        if (pings[netId].tStunSent != -1)
                        {
                            PingInfo pi = pings[netId];

                            pi.lastSampleUtc=DateTime.UtcNow;
                            pi.tLastStunRecv = packet.TimeStampRelativeMSec;
                            pi.ping = packet.TimeStampRelativeMSec - pi.tStunSent;

                            pi.pingSamples[pi.cnt++ % N_SAMPLES] = pi.ping;
                            if (pi.cnt >= N_SAMPLES)
                            {   // After N_SAMPLES measurements, compute average ping and jitter
                                pi.avgPing = 0;
                                for (int i = 0; i < N_SAMPLES; i++)
                                    pi.avgPing += pi.pingSamples[i];
                                pi.avgPing /= N_SAMPLES;

                                pi.jitter = 0;
                                for (int i = 0; i < N_SAMPLES; i++)
                                    pi.jitter += Math.Pow(pi.pingSamples[i] - pi.avgPing, 2);
                                pi.jitter = Math.Sqrt(pi.jitter / N_SAMPLES);
                            }

                            pings[netId].tStunSent = -1;
                        }
                    }
                }
            }
        }
    }
}
