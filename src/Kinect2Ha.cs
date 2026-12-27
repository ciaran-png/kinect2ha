// Kinect2Ha.cs - publishes Kinect v2 body facts to Home Assistant.
//
// People counted and placed in zones of a room, seated or standing, and a few hand
// gestures, sent over MQTT with Home Assistant discovery. An optional UDP side channel sends
// the upper-body joints of every tracked body in room coordinates. It is off unless
// joints_udp_host is set in the config, publishes nothing to MQTT or Home Assistant and
// changes nothing else in this file's behaviour. See SendJoints.
//
// WHY C# AND NOT PYTHON
//   The Microsoft.Kinect managed assembly comes with the Kinect for Windows SDK 2.0, and the
//   in-box .NET Framework compiler at
//     C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe
//   builds this file with no Visual Studio, no .NET SDK, no NuGet and no pip. One dependency,
//   and it is the same DLL that Body Basics-D2D and the Configuration Verifier use.
//
// WHY MQTT AND NOT REST EVENTS
//   The REST lane is still here (transport = rest) but MQTT discovery is the default, because
//   of one thing REST cannot do: a last will. An MQTT client registers "publish offline to
//   <mqtt_base>/availability if I vanish", so the broker itself marks every entity
//   unavailable when this program stops. Over REST the last event just sits there looking like
//   a fact, and the only defence is a heartbeat that Home Assistant has to be taught to
//   distrust. Discovery also means these entities exist without editing a single HA config
//   file.
//
// BUILD
//   build.cmd            (or read it: one csc line)
//
// CONSTRAINTS THIS FILE OBEYS
//   * C# 5 only. The in-box csc is the legacy compiler: no string interpolation, no ?., no
//     nameof, no expression-bodied members. Keep it that way or build.cmd stops working.
//   * Body frames only. No colour, infrared, depth, body-index or audio reader is ever
//     created in this file.
//   * No frames, no images, no identities on disk. Bodies are b1..b6 for the session only.
//   * Secrets (the HA token, the MQTT password) are read from files, never logged, never
//     printed, never in an error message, and never in a URL.
//   * This program only ever PUBLISHES FACTS. It calls no services, turns nothing on and
//     nothing off. Every decision to act belongs to Home Assistant.

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using Microsoft.Kinect;

namespace Kinect2HaApp
{
    // ------------------------------------------------------------------ config

    internal class Conf
    {
        private readonly Dictionary<string, string> _d =
            new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        public Conf(string path)
        {
            if (!File.Exists(path)) throw new FileNotFoundException("config not found: " + path);
            foreach (string raw in File.ReadAllLines(path))
            {
                string line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#") || line.StartsWith(";")) continue;
                int eq = line.IndexOf('=');
                if (eq <= 0) continue;
                _d[line.Substring(0, eq).Trim()] = line.Substring(eq + 1).Trim();
            }
        }

        public bool Has(string k) { return _d.ContainsKey(k); }

        public string Str(string k, string dflt)
        {
            string v;
            return _d.TryGetValue(k, out v) && v.Length > 0 ? v : dflt;
        }

        public double Num(string k, double dflt)
        {
            string v;
            double r;
            if (_d.TryGetValue(k, out v) && double.TryParse(v, NumberStyles.Float, CultureInfo.InvariantCulture, out r)) return r;
            return dflt;
        }

        public int Int(string k, int dflt) { return (int)Num(k, dflt); }

        public bool Flag(string k, bool dflt)
        {
            string v;
            if (!_d.TryGetValue(k, out v)) return dflt;
            v = v.Trim().ToLowerInvariant();
            return v == "1" || v == "true" || v == "yes" || v == "on";
        }
    }

    // ------------------------------------------------------------------ HA REST sink

    // One worker thread, a bounded queue, and a hard rule: the frame thread never blocks and
    // never retries. A wedged Home Assistant must not be able to stall body tracking.
    internal class HaSink
    {
        private readonly string _url;       // e.g. http://homeassistant.local:8123
        private readonly string _token;     // never logged, never printed
        private readonly bool _dry;
        private readonly Queue<KeyValuePair<string, string>> _q = new Queue<KeyValuePair<string, string>>();
        private readonly object _lock = new object();
        private readonly Thread _worker;
        private volatile bool _stop;

        private volatile int _fails;
        private bool _saidDown;
        private DateTime _backoffUntil = DateTime.MinValue;

        public int Dropped;
        public int Sent;
        public bool Healthy { get { return _fails < 5; } }

        public HaSink(string url, string token, bool dryRun)
        {
            _url = url.TrimEnd('/');
            _token = token;
            _dry = dryRun;
            _worker = new Thread(Pump);
            _worker.IsBackground = true;
            _worker.Start();
        }

        public void Post(string eventType, string jsonBody)
        {
            lock (_lock)
            {
                if (_q.Count >= 200) { _q.Dequeue(); Dropped++; }
                _q.Enqueue(new KeyValuePair<string, string>(eventType, jsonBody));
                Monitor.Pulse(_lock);
            }
        }

        public void Stop()
        {
            _stop = true;
            lock (_lock) { Monitor.PulseAll(_lock); }
            _worker.Join(2000);
        }

        private void Pump()
        {
            while (!_stop)
            {
                KeyValuePair<string, string> item;
                lock (_lock)
                {
                    while (_q.Count == 0 && !_stop) Monitor.Wait(_lock, 250);
                    if (_stop) return;
                    item = _q.Dequeue();
                }

                if (_dry) { Sent++; continue; }
                if (DateTime.UtcNow < _backoffUntil) { Dropped++; continue; }

                try
                {
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(_url + "/api/events/" + item.Key);
                    req.Method = "POST";
                    req.ContentType = "application/json";
                    req.Timeout = 4000;
                    req.ReadWriteTimeout = 4000;
                    req.Headers["Authorization"] = "Bearer " + _token;
                    byte[] body = Encoding.UTF8.GetBytes(item.Value);
                    req.ContentLength = body.Length;
                    using (Stream s = req.GetRequestStream()) s.Write(body, 0, body.Length);
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    {
                        if ((int)resp.StatusCode < 300)
                        {
                            _fails = 0;
                            Sent++;
                            if (_saidDown) { Console.Error.WriteLine("[kinect2ha] home assistant answering again"); _saidDown = false; }
                        }
                        else { Fail((int)resp.StatusCode + " from HA"); }
                    }
                }
                catch (Exception ex)
                {
                    // The message can carry the URL but never the token; the token only ever
                    // lives in a header we build here.
                    Fail(ex.Message);
                }
            }
        }

        private void Fail(string why)
        {
            _fails++;
            Dropped++;
            if (_fails >= 5)
            {
                // Say it once, then keep quiet and keep retrying every ten seconds. A log that
                // screams once a frame is a log nobody reads.
                if (!_saidDown)
                {
                    Console.Error.WriteLine("[kinect2ha] home assistant unreachable (" + why + "); retrying every 10 s");
                    _saidDown = true;
                }
                _backoffUntil = DateTime.UtcNow.AddSeconds(10);
            }
        }
    }

    // ------------------------------------------------------------------ MQTT 3.1.1 sink

    // A publish-only MQTT client, hand-rolled because the whole point of this program is that
    // it builds with the in-box compiler and no package manager. It speaks exactly four packet
    // types: CONNECT, CONNACK, PUBLISH (QoS 0) and PINGREQ. It never subscribes, so there is no
    // inbound routing to get wrong; a reader thread drains and discards whatever the broker
    // sends and notices when the socket dies.
    //
    // The last will is the reason this class exists. It is registered in CONNECT, so the broker
    // publishes "offline" on the availability topic the moment this process stops answering,
    // and Home Assistant greys every Kinect entity out instead of believing a stale number.
    internal class MqttSink
    {
        internal class Msg
        {
            public string Topic;
            public string Payload;
            public bool Retain;
        }

        private readonly string _host;
        private readonly int _port;
        private readonly string _clientId;
        private readonly string _user;
        private readonly string _pass;     // never logged, never printed
        private readonly string _willTopic;
        private readonly int _keepAlive;
        private readonly bool _dry;

        private readonly Queue<Msg> _q = new Queue<Msg>();
        private readonly object _lock = new object();
        private readonly Thread _worker;
        private volatile bool _stop;

        private TcpClient _tcp;
        private NetworkStream _net;
        private volatile bool _up;
        private bool _saidDown;
        private long _lastPing;

        public int Sent;
        public int Dropped;
        public int Connects;
        public bool Healthy { get { return _up; } }

        // Republished on every (re)connect, because a broker restart forgets retained messages
        // that a client is not there to re-send.
        public List<Msg> OnConnect = new List<Msg>();

        public MqttSink(string host, int port, string clientId, string user, string pass,
                        string willTopic, int keepAliveS, bool dryRun)
        {
            _host = host; _port = port; _clientId = clientId;
            _user = user; _pass = pass; _willTopic = willTopic;
            _keepAlive = keepAliveS < 10 ? 10 : keepAliveS;
            _dry = dryRun;
            _worker = new Thread(Pump);
            _worker.IsBackground = true;
            _worker.Start();
        }

        public void AddOnConnect(string topic, string payload, bool retain)
        {
            var m = new Msg();
            m.Topic = topic; m.Payload = payload; m.Retain = retain;
            OnConnect.Add(m);
        }

        public void Publish(string topic, string payload, bool retain)
        {
            var m = new Msg();
            m.Topic = topic; m.Payload = payload; m.Retain = retain;
            lock (_lock)
            {
                if (_q.Count >= 400) { _q.Dequeue(); Dropped++; }
                _q.Enqueue(m);
                Monitor.Pulse(_lock);
            }
        }

        public void Stop()
        {
            // Say goodbye politely if we can, so the availability topic reads offline rather
            // than waiting for the keep-alive to expire.
            try { if (_up) WritePublish(_willTopic, "offline", true); }
            catch { }
            _stop = true;
            lock (_lock) { Monitor.PulseAll(_lock); }
            _worker.Join(2500);
            Close();
        }

        private static long NowMs() { return DateTime.UtcNow.Ticks / TimeSpan.TicksPerMillisecond; }

        private void Pump()
        {
            while (!_stop)
            {
                if (_dry)
                {
                    Msg d = null;
                    lock (_lock) { if (_q.Count > 0) d = _q.Dequeue(); else Monitor.Wait(_lock, 250); }
                    if (d != null) Sent++;
                    continue;
                }

                if (!_up)
                {
                    if (!Connect())
                    {
                        // Drain anything that queued while we were down rather than delivering
                        // a burst of stale postures on reconnect.
                        lock (_lock) { while (_q.Count > 0) { _q.Dequeue(); Dropped++; } }
                        for (int i = 0; i < 20 && !_stop; i++) Thread.Sleep(250);
                        continue;
                    }
                }

                Msg m = null;
                lock (_lock)
                {
                    if (_q.Count > 0) m = _q.Dequeue();
                    else Monitor.Wait(_lock, 200);
                }

                try
                {
                    if (m != null) { WritePublish(m.Topic, m.Payload, m.Retain); Sent++; }
                    long now = NowMs();
                    if (now - _lastPing >= _keepAlive * 500L)
                    {
                        WriteRaw(new byte[] { 0xC0, 0x00 });
                        _lastPing = now;
                    }
                }
                catch (Exception ex)
                {
                    Down(ex.Message);
                }
            }
        }

        private bool Connect()
        {
            try
            {
                Close();
                _tcp = new TcpClient();
                IAsyncResult ar = _tcp.BeginConnect(_host, _port, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(4000)) throw new IOException("connect timed out");
                _tcp.EndConnect(ar);
                _tcp.NoDelay = true;
                _net = _tcp.GetStream();
                _net.ReadTimeout = 6000;
                _net.WriteTimeout = 6000;

                byte[] connect = BuildConnect();
                _net.Write(connect, 0, connect.Length);
                _net.Flush();

                // CONNACK: 0x20 0x02 <flags> <return code>
                byte[] ack = new byte[4];
                int got = 0;
                while (got < 4)
                {
                    int n = _net.Read(ack, got, 4 - got);
                    if (n <= 0) throw new IOException("broker closed during CONNACK");
                    got += n;
                }
                if (ack[0] != 0x20) throw new IOException("not a CONNACK");
                if (ack[3] != 0x00) throw new IOException("broker refused the connection, code " + ack[3]);

                _net.ReadTimeout = Timeout.Infinite;
                _up = true;
                Connects++;
                _lastPing = NowMs();

                var reader = new Thread(Drain);
                reader.IsBackground = true;
                reader.Start(_net);

                // Availability first, then discovery, so Home Assistant never sees a config
                // arrive for something it already believes is offline.
                WritePublish(_willTopic, "online", true);
                foreach (Msg m in OnConnect) WritePublish(m.Topic, m.Payload, m.Retain);

                Console.WriteLine("[kinect2ha] mqtt connected to " + _host + ":" + _port +
                                  " as " + _clientId + " (connect #" + Connects + ")");
                _saidDown = false;
                return true;
            }
            catch (Exception ex)
            {
                if (!_saidDown)
                {
                    // The exception text can name the host and port. It cannot name the
                    // password, which only ever exists inside BuildConnect's byte array.
                    Console.Error.WriteLine("[kinect2ha] mqtt " + _host + ":" + _port +
                                            " unreachable (" + ex.Message + "); retrying every 5 s");
                    _saidDown = true;
                }
                Close();
                return false;
            }
        }

        private void Drain(object o)
        {
            var net = (NetworkStream)o;
            var buf = new byte[256];
            try
            {
                while (!_stop)
                {
                    int n = net.Read(buf, 0, buf.Length);
                    if (n <= 0) break;
                }
            }
            catch { }
            if (!_stop && ReferenceEquals(net, _net)) Down("broker closed the socket");
        }

        private void Down(string why)
        {
            if (_up)
            {
                _up = false;
                Console.Error.WriteLine("[kinect2ha] mqtt link lost (" + why + ")");
            }
            Close();
        }

        private void Close()
        {
            try { if (_net != null) _net.Close(); } catch { }
            try { if (_tcp != null) _tcp.Close(); } catch { }
            _net = null; _tcp = null;
            _up = false;
        }

        // ---- wire format -------------------------------------------------

        private static void PutString(List<byte> b, string s)
        {
            byte[] u = Encoding.UTF8.GetBytes(s == null ? "" : s);
            b.Add((byte)(u.Length >> 8));
            b.Add((byte)(u.Length & 0xFF));
            b.AddRange(u);
        }

        private static void PutRemainingLength(List<byte> b, int len)
        {
            do
            {
                int digit = len % 128;
                len /= 128;
                if (len > 0) digit |= 0x80;
                b.Add((byte)digit);
            } while (len > 0);
        }

        private byte[] BuildConnect()
        {
            var vh = new List<byte>();
            PutString(vh, "MQTT");
            vh.Add(0x04);                       // protocol level 4 = MQTT 3.1.1

            byte flags = 0x02;                  // clean session
            flags |= 0x04;                      // will flag
            flags |= 0x20;                      // will retain
            if (_user != null && _user.Length > 0) flags |= 0x80;
            if (_pass != null && _pass.Length > 0) flags |= 0x40;
            vh.Add(flags);

            vh.Add((byte)(_keepAlive >> 8));
            vh.Add((byte)(_keepAlive & 0xFF));

            PutString(vh, _clientId);
            PutString(vh, _willTopic);
            PutString(vh, "offline");
            if ((flags & 0x80) != 0) PutString(vh, _user);
            if ((flags & 0x40) != 0) PutString(vh, _pass);

            var pkt = new List<byte>();
            pkt.Add(0x10);
            PutRemainingLength(pkt, vh.Count);
            pkt.AddRange(vh);
            return pkt.ToArray();
        }

        private void WritePublish(string topic, string payload, bool retain)
        {
            var vh = new List<byte>();
            PutString(vh, topic);
            vh.AddRange(Encoding.UTF8.GetBytes(payload == null ? "" : payload));

            var pkt = new List<byte>();
            pkt.Add((byte)(0x30 | (retain ? 0x01 : 0x00)));   // PUBLISH, QoS 0, no dup
            PutRemainingLength(pkt, vh.Count);
            pkt.AddRange(vh);
            WriteRaw(pkt.ToArray());
        }

        private void WriteRaw(byte[] b)
        {
            NetworkStream net = _net;
            if (net == null) throw new IOException("no mqtt socket");
            lock (net) { net.Write(b, 0, b.Length); net.Flush(); }
        }
    }

    // ------------------------------------------------------------------ room frame

    // Turns a Kinect camera-space point into a floor position in the room frame, and that
    // position into a zone name.
    //
    // THE FRAME (metres on the floor, x and z; heights are metres above the floor):
    //   yaw 0 = -Z, +90 = +X.
    //   So the horizontal forward unit is (sin yaw, -cos yaw) in (x, z), and the sensor's own
    //   left is (-cos yaw, -sin yaw). With the sensor at (0, 0) and yaw 180, z is metres in
    //   front of the sensor and x is metres to the sensor's left.
    //
    // THE MATH, in two steps.
    //   1. Level the point. The Kinect reports FloorClipPlane as the floor's up-normal in
    //      camera coordinates plus the sensor's height above it, which encodes the real tilt
    //      AND the real roll. Project the camera's own +Z onto the floor plane to get a
    //      horizontal forward axis, take the cross product with the normal for the horizontal
    //      left axis, and the point becomes (forward, left, height) with the mount's tilt
    //      removed by measurement rather than by trusting a number in a config file.
    //   2. Swing by yaw into the room. Only the compass bearing is left, and the sensor cannot
    //      measure that, so it comes from the config: room_sensor_yaw_deg.
    //
    //   When the sensor cannot find the floor, step 1 falls back to a normal synthesised from
    //   the configured tilt, the height falls back to the configured mount height, and the
    //   published floor_ok goes false so Home Assistant can refuse to act on a guess.
    //
    // Checked by round trip: six room points projected into camera space and back land on
    // themselves to within 1e-15 m, on both the floor-plane path and the tilt fallback.
    internal class Room
    {
        public double Sx, Sz, Sh;          // sensor floor position and height, room frame
        public double YawDeg, TiltDeg;     // aim
        public bool XIsLeft;               // Kinect camera +X is the sensor's left (MS doc)
        public double[] PolyX, PolyZ;      // room interior polygon
        private readonly List<double[]> _zones = new List<double[]>();
        private readonly List<string> _zoneNames = new List<string>();

        public double MeasuredTiltDeg = double.NaN;
        public double MeasuredHeight = double.NaN;

        public void AddZone(string name, string spec)
        {
            // "x0,x1,z0,z1"
            string[] p = spec.Split(',');
            if (p.Length != 4) return;
            var r = new double[4];
            for (int i = 0; i < 4; i++)
                if (!double.TryParse(p[i].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out r[i])) return;
            if (r[0] > r[1]) { double t = r[0]; r[0] = r[1]; r[1] = t; }
            if (r[2] > r[3]) { double t = r[2]; r[2] = r[3]; r[3] = t; }
            _zones.Add(r);
            _zoneNames.Add(name);
        }

        public void SetPolygon(string spec)
        {
            // "x,z;x,z;..."
            string[] pts = spec.Split(';');
            var xs = new List<double>();
            var zs = new List<double>();
            foreach (string pt in pts)
            {
                string[] c = pt.Split(',');
                if (c.Length != 2) continue;
                double x, z;
                if (!double.TryParse(c[0].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out x)) continue;
                if (!double.TryParse(c[1].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out z)) continue;
                xs.Add(x); zs.Add(z);
            }
            if (xs.Count < 3) return;
            PolyX = xs.ToArray();
            PolyZ = zs.ToArray();
        }

        public bool InRoom(double x, double z)
        {
            if (PolyX == null) return true;
            bool inside = false;
            int n = PolyX.Length;
            for (int i = 0, j = n - 1; i < n; j = i++)
            {
                if ((PolyZ[i] > z) != (PolyZ[j] > z))
                {
                    double xi = PolyX[i] + (z - PolyZ[i]) * (PolyX[j] - PolyX[i]) / (PolyZ[j] - PolyZ[i]);
                    if (x < xi) inside = !inside;
                }
            }
            return inside;
        }

        // Zones are checked in the order they were configured and the first hit wins, so the
        // rectangles are allowed to be generous at the edges without fighting each other.
        // Anything inside the room polygon that matches nothing is "mid"; anything outside it
        // is "other", which is how a body seen through an open door in the next room stops
        // counting as someone in this one.
        public string Zone(double x, double z)
        {
            if (!InRoom(x, z)) return "other";
            for (int i = 0; i < _zones.Count; i++)
            {
                double[] r = _zones[i];
                if (x >= r[0] && x <= r[1] && z >= r[2] && z <= r[3]) return _zoneNames[i];
            }
            return "mid";
        }

        public void ToRoom(CameraSpacePoint p, Vector4 floor, bool floorOk,
                           out double x, out double z, out double h)
        {
            double nx, ny, nz, w;
            if (floorOk)
            {
                double len = Math.Sqrt(floor.X * floor.X + floor.Y * floor.Y + floor.Z * floor.Z);
                nx = floor.X / len; ny = floor.Y / len; nz = floor.Z / len;
                w = floor.W;
                MeasuredTiltDeg = Math.Atan2(-nz, ny) * 180.0 / Math.PI;
                MeasuredHeight = w;
            }
            else
            {
                // World up seen from a camera nosed down by TiltDeg leans back, so the z term
                // is negative. Getting this sign wrong is the single easiest way to put a body
                // on the far side of the room, which is why the round trip above exists.
                double t = TiltDeg * Math.PI / 180.0;
                nx = 0.0; ny = Math.Cos(t); nz = -Math.Sin(t);
                w = Sh;
            }

            h = nx * p.X + ny * p.Y + nz * p.Z + w;

            // Camera +Z projected onto the floor plane = the horizontal forward axis.
            double d = nz;                       // (0,0,1) . n
            double fx = -d * nx, fy = -d * ny, fz = 1.0 - d * nz;
            double fl = Math.Sqrt(fx * fx + fy * fy + fz * fz);
            if (fl < 1e-9) { x = double.NaN; z = double.NaN; return; }
            fx /= fl; fy /= fl; fz /= fl;

            // n x f = the horizontal left axis (it is +X when the mount is level).
            double lx = ny * fz - nz * fy;
            double ly = nz * fx - nx * fz;
            double lz = nx * fy - ny * fx;

            double fwd = p.X * fx + p.Y * fy + p.Z * fz;
            double left = p.X * lx + p.Y * ly + p.Z * lz;
            if (!XIsLeft) left = -left;

            double yaw = YawDeg * Math.PI / 180.0;
            double Fx = Math.Sin(yaw), Fz = -Math.Cos(yaw);
            double Lx = -Math.Cos(yaw), Lz = -Math.Sin(yaw);

            x = Sx + fwd * Fx + left * Lx;
            z = Sz + fwd * Fz + left * Lz;
        }
    }

    // ------------------------------------------------------------------ per-body state

    internal class Sample
    {
        public long Ticks;
        public double X, Y, Z;
    }

    // One hand's raise machinery, added with the typing false-positive fix.
    // Trail is that hand's floor-relative height over the travel window; everything else is
    // this frame's verdict, kept on the object so the gates, the confidence and the debug
    // line can never disagree about what the frame looked like.
    internal class HandRaiseState
    {
        public readonly List<Sample> Trail = new List<Sample>();
        public double HeightM = double.NaN;
        public double ShoulderM = double.NaN;
        public double Rise;
        public int HoldFrames, HoldClean;
        // Round 2: frames of the hold that met hand_raise_required_joints, and frames whose
        // shoulder / head came back Tracked. The last two are a confidence bonus only. They
        // are NOT allowed to refuse anything, because from the test mount they are Inferred on a
        // real raise and Tracked while typing, which is backwards.
        public int ReqFrames, ShldFrames, HeadFrames;
        public double ReqFrac;
        public bool Usable;
        public bool Base, Geom, Clean, Up;
        public string Reason = "";
        public Joint H, E, S;
        public TrackingState HeadTs;

        // The three terms the published confidence is built from, kept so both the event and
        // the debug line can show the split instead of one opaque number.
        public double ConfTracked, ConfTravel, ConfMargin, ConfAux, Conf;

        public void Reset()
        {
            Trail.Clear();
            Rise = 0; HoldFrames = 0; HoldClean = 0;
            ReqFrames = 0; ShldFrames = 0; HeadFrames = 0; ReqFrac = 0; Usable = false;
            Base = false; Geom = false; Clean = false; Up = false;
            Reason = "";
            ConfTracked = 0; ConfTravel = 0; ConfMargin = 0; ConfAux = 0; Conf = 0;
        }
    }

    internal class BodyState
    {
        public string Slot;
        public long LastSeen;
        public long FirstSeen;

        // --- the phantom filter's whole memory --------------------------------
        // Head is a decimated trail of head-joint positions over the last
        // phantom_still_ms; HandEverTracked is a one-way latch for this body's
        // lifetime only. Both die with the slot in Reap, which is the same
        // ephemeral-identity rule the rest of this file keeps.
        public readonly List<Sample> Head = new List<Sample>();
        public bool HandEverTracked;
        public bool Phantom;

        public string Posture = "unknown";
        public string PendingPosture = "unknown";
        public long PendingSince;

        public double HeadHeightEma = double.NaN;

        public double RoomX = double.NaN;
        public double RoomZ = double.NaN;
        public string Zone = "unknown";
        public string PendingZone = "unknown";
        public long ZoneSince;
        public double RangeM = double.NaN;

        public long RightRaisedSince;
        public long LeftRaisedSince;
        public long BothUpSince;
        public bool RaiseFired;
        public bool LongRaiseFired;
        public bool BothUpFired;
        public string HandUp = "none";

        public long LastGesture;
        public long LastSwipe;

        public readonly List<Sample> Right = new List<Sample>();
        public readonly List<Sample> Left = new List<Sample>();

        // --- hand-raise gates -------------------------------------------------
        public readonly HandRaiseState RaiseR = new HandRaiseState();
        public readonly HandRaiseState RaiseL = new HandRaiseState();
        public long LastGestureDebug;
        public string LastDebugReason = "";
    }

    // ------------------------------------------------------------------ main

    internal static class Program
    {
        private static Conf C;
        private static HaSink Ha;
        private static MqttSink Mq;
        private static Room R;

        private static KinectSensor _sensor;
        private static BodyFrameReader _reader;
        private static Body[] _bodies;

        private static readonly Dictionary<ulong, BodyState> _tracked = new Dictionary<ulong, BodyState>();
        private static readonly bool[] _slotUsed = new bool[6];

        private static string _engaged = "none";
        private static long _engagedUntil;

        private static long _seq;
        private static long _lastStatePost;
        private static long _lastHeartbeat;
        private static int _frames;
        private static long _fpsWindowStart;
        private static double _fps;
        private static long _started;

        private static string _stateEvent, _gestureEvent, _hostName, _logDir, _heartbeatFile;
        private static string _heightSource = "none";
        private static double _estH = double.NaN;
        private static string _base, _availTopic, _stateTopic, _gestureTopic;
        private static bool _dry, _useMqtt, _useRest;

        // Optional joint side channel (see SendJoints). Null = off.
        private static UdpClient _jointsUdp;
        private static IPEndPoint _jointsEp;
        private static int _jointsEvery = 1;
        private static long _jointsSeq;
        private static long _jointsFrame;
        private static long _jointsLastIdle;
        private static long _jointsErrLogged;

        private static long NowMs() { return DateTime.UtcNow.Ticks / TimeSpan.TicksPerMillisecond; }

        private static int Main(string[] args)
        {
            string dir = AppDomain.CurrentDomain.BaseDirectory;
            string confPath = args.Length > 0 ? args[0] : Path.Combine(dir, "kinect2ha.conf");

            try { C = new Conf(confPath); }
            catch (Exception ex) { Console.Error.WriteLine("[kinect2ha] " + ex.Message); return 2; }

            _dry           = C.Flag("dry_run", true);
            _stateEvent    = C.Str("state_event", "kinect_state");
            _gestureEvent  = C.Str("gesture_event", "kinect_gesture");
            _hostName      = C.Str("host_name", Environment.MachineName);
            _logDir        = C.Str("log_dir", Path.Combine(dir, "events"));
            _heartbeatFile = C.Str("heartbeat_file", Path.Combine(dir, "kinect2ha.heartbeat"));

            string transport = C.Str("transport", "mqtt").ToLowerInvariant();
            _useMqtt = transport == "mqtt" || transport == "both";
            _useRest = transport == "rest" || transport == "both";

            _base         = C.Str("mqtt_base", "kinect2ha").TrimEnd('/');
            _availTopic   = _base + "/availability";
            _stateTopic   = _base + "/state";
            _gestureTopic = _base + "/gesture";

            Directory.CreateDirectory(_logDir);
            string hbDir = Path.GetDirectoryName(_heartbeatFile);
            if (!string.IsNullOrEmpty(hbDir)) Directory.CreateDirectory(hbDir);

            LoadRoom();

            // Joint side channel. Absent or empty joints_udp_host means it does not exist:
            // no socket is opened and SendJoints is never called.
            string jointsHost = C.Str("joints_udp_host", "");
            if (jointsHost.Length > 0)
            {
                try
                {
                    IPAddress jip;
                    if (!IPAddress.TryParse(jointsHost, out jip)) jip = Dns.GetHostAddresses(jointsHost)[0];
                    _jointsEp = new IPEndPoint(jip, C.Int("joints_udp_port", 8798));
                    _jointsEvery = Math.Max(1, C.Int("joints_udp_every", 1));
                    _jointsUdp = new UdpClient();
                    Console.WriteLine("[kinect2ha] joints side channel -> udp " + _jointsEp + " every " + _jointsEvery + " frame(s)");
                }
                catch (Exception ex)
                {
                    _jointsUdp = null;
                    Console.Error.WriteLine("[kinect2ha] joints side channel disabled: " + ex.Message);
                }
            }

            if (_useRest)
            {
                string token = "";
                string tokenFile = C.Str("token_file", "ha_token.txt");
                if (!Path.IsPathRooted(tokenFile)) tokenFile = Path.Combine(dir, tokenFile);
                if (File.Exists(tokenFile)) token = File.ReadAllText(tokenFile).Trim();

                if (!_dry && token.Length == 0)
                {
                    Console.Error.WriteLine("[kinect2ha] dry_run is off but there is no token in " + tokenFile + ". Refusing to run half-armed.");
                    return 3;
                }
                Ha = new HaSink(C.Str("ha_url", "http://homeassistant.local:8123"), token, _dry);
            }

            if (_useMqtt)
            {
                string user = "", pass = "";
                string credFile = C.Str("mqtt_creds_file", "mqtt_creds.txt");
                if (!Path.IsPathRooted(credFile)) credFile = Path.Combine(dir, credFile);
                if (File.Exists(credFile))
                {
                    string raw = File.ReadAllText(credFile).Trim();
                    int colon = raw.IndexOf(':');
                    if (colon > 0) { user = raw.Substring(0, colon); pass = raw.Substring(colon + 1); }
                }
                if (!_dry && user.Length == 0)
                {
                    Console.Error.WriteLine("[kinect2ha] dry_run is off but there is no 'user:pass' in " + credFile + ". Refusing to run half-armed.");
                    return 3;
                }

                Mq = new MqttSink(C.Str("mqtt_host", "homeassistant.local"),
                                  C.Int("mqtt_port", 1883),
                                  C.Str("mqtt_client_id", "kinect2ha") + "-" +
                                      System.Diagnostics.Process.GetCurrentProcess().Id,
                                  user, pass, _availTopic,
                                  C.Int("mqtt_keepalive_s", 30), _dry);
                BuildDiscovery(Mq);
            }

            _sensor = KinectSensor.GetDefault();
            if (_sensor == null) { Console.Error.WriteLine("[kinect2ha] no Kinect sensor"); return 4; }

            // Before the reader is attached, because the first frame can land inside the next
            // two statements and an uptime measured from zero reads as 58 years.
            _started = NowMs();
            _fpsWindowStart = _started;

            _sensor.IsAvailableChanged += OnAvailability;
            _sensor.Open();

            // Body frames only. The colour and IR sources are never opened.
            _reader = _sensor.BodyFrameSource.OpenReader();
            _reader.FrameArrived += OnBodyFrame;

            Console.WriteLine("[kinect2ha] running. dry_run=" + (_dry ? "TRUE (nothing is published)" : "false") +
                              "  transport=" + transport + "  events -> " + _logDir);
            Console.WriteLine("[kinect2ha] room frame: sensor (" +
                              R.Sx.ToString("F2", CultureInfo.InvariantCulture) + ", " +
                              R.Sz.ToString("F2", CultureInfo.InvariantCulture) + ") at " +
                              R.Sh.ToString("F2", CultureInfo.InvariantCulture) + " m, yaw " +
                              R.YawDeg.ToString("F0", CultureInfo.InvariantCulture) + ", tilt " +
                              R.TiltDeg.ToString("F0", CultureInfo.InvariantCulture));
            Console.WriteLine("[kinect2ha] Ctrl+C to stop.");

            var quit = new ManualResetEvent(false);
            Console.CancelKeyPress += delegate(object s, ConsoleCancelEventArgs e) { e.Cancel = true; quit.Set(); };
            quit.WaitOne();

            if (_reader != null) _reader.Dispose();
            if (_sensor != null) _sensor.Close();
            if (Ha != null) Ha.Stop();
            if (Mq != null) Mq.Stop();
            Console.WriteLine("[kinect2ha] stopped.");
            return 0;
        }

        private static void LoadRoom()
        {
            R = new Room();
            R.Sx = C.Num("room_sensor_x", 0.0);
            R.Sz = C.Num("room_sensor_z", 0.0);
            R.Sh = C.Num("sensor_height_m", 1.50);
            R.YawDeg = C.Num("room_sensor_yaw_deg", 180.0);
            R.TiltDeg = C.Num("room_sensor_tilt_deg", 0.0);
            R.XIsLeft = C.Flag("camera_x_left", true);
            R.SetPolygon(C.Str("room_poly", ""));
            // Order matters: first hit wins.
            R.AddZone("desk", C.Str("zone_desk", ""));
            R.AddZone("bed",  C.Str("zone_bed",  ""));
            R.AddZone("door", C.Str("zone_door", ""));
        }

        private static void OnAvailability(object sender, IsAvailableChangedEventArgs e)
        {
            Console.WriteLine("[kinect2ha] sensor available = " + e.IsAvailable);
        }

        // -------------------------------------------------------------- frames

        private static void OnBodyFrame(object sender, BodyFrameArrivedEventArgs e)
        {
            long now = NowMs();

            using (BodyFrame frame = e.FrameReference.AcquireFrame())
            {
                if (frame == null) return;
                if (_bodies == null) _bodies = new Body[frame.BodyCount];
                frame.GetAndRefreshBodyData(_bodies);

                // The floor plane arrives in two halves and they fail separately. The NORMAL
                // (x, y, z) is the sensor's measured attitude: it carries the real tilt and
                // the real roll, and it is what levels a camera-space point into the room.
                // W is the sensor's measured height above that plane, and the SDK can return
                // a good normal with W = 0 (seen live on a high mount tilted steeply down),
                // which is the SDK saying it has an attitude but no floor distance.
                //
                // Treating that as one flag is how a head ends up below the floor and every
                // posture reads "seated". So: plane_ok gates the geometry, height_ok gates the datum,
                // and when the datum is missing the configured mount height stands in and the
                // published height_source says so.
                Vector4 floor = frame.FloorClipPlane;
                bool planeOk = (floor.X * floor.X + floor.Y * floor.Y + floor.Z * floor.Z) > 0.5f;
                double sensorH = C.Num("sensor_height_m", 1.50);
                bool heightOk = planeOk && floor.W > 0.3f;
                if (planeOk && !heightOk) floor.W = (float)sensorH;
                bool floorOk = planeOk;
                _heightSource = heightOk ? "measured" : (planeOk ? "configured" : "none");

                _frames++;
                if (now - _fpsWindowStart >= 2000)
                {
                    _fps = _frames * 1000.0 / (now - _fpsWindowStart);
                    _frames = 0;
                    _fpsWindowStart = now;
                }

                int count = 0;
                int inRoom = 0;
                int phantoms = 0;
                bool changed = false;
                bool anyHand = false;
                string handWhich = "none";
                var postures = new List<string>();
                var zoneCount = new Dictionary<string, int>();
                zoneCount["desk"] = 0; zoneCount["bed"] = 0; zoneCount["door"] = 0;
                zoneCount["mid"] = 0; zoneCount["other"] = 0;

                foreach (Body b in _bodies)
                {
                    if (b == null || !b.IsTracked) continue;

                    BodyState st = SlotFor(b.TrackingId, now);
                    st.LastSeen = now;

                    Joint head = b.Joints[JointType.Head];
                    Joint spine = b.Joints[JointType.SpineMid];
                    Joint hipBase = b.Joints[JointType.SpineBase];
                    Joint hr = b.Joints[JointType.HandRight];
                    Joint hl = b.Joints[JointType.HandLeft];

                    // The phantom gate sits ABOVE the count on purpose. A phantom is not a
                    // person, so nothing below this line may see it: not bodies, not in_room,
                    // not the zone tallies, not bodies_detail, not a gesture. It is still
                    // tracked and still holds its slot, because it has to be re-admitted the
                    // instant it moves.
                    if (UpdatePhantom(st, b, head, now, ref changed)) { phantoms++; continue; }

                    count++;

                    if (head.TrackingState == TrackingState.NotTracked) continue;

                    double headH = Height(head.Position, floor, floorOk, sensorH);
                    st.HeadHeightEma = double.IsNaN(st.HeadHeightEma)
                        ? headH
                        : st.HeadHeightEma * 0.80 + headH * 0.20;

                    if (UpdatePosture(st, now)) changed = true;

                    // --- where on the floor ---------------------------------------------
                    // The pelvis is the body's own floor position. It is the joint least
                    // thrown by an arm, and when it is occluded (the desk hides it from this
                    // mount) the SDK still infers it rather than dropping it, so fall through
                    // mid-spine to the head only when there is nothing better.
                    Joint anchor = hipBase;
                    if (anchor.TrackingState == TrackingState.NotTracked) anchor = spine;
                    if (anchor.TrackingState == TrackingState.NotTracked) anchor = head;

                    double rx, rz, rh;
                    R.ToRoom(anchor.Position, floor, floorOk, out rx, out rz, out rh);
                    if (!double.IsNaN(rx))
                    {
                        // A light EMA: the pelvis wanders a few centimetres per frame and a
                        // zone boundary should not be crossed by noise.
                        st.RoomX = double.IsNaN(st.RoomX) ? rx : st.RoomX * 0.75 + rx * 0.25;
                        st.RoomZ = double.IsNaN(st.RoomZ) ? rz : st.RoomZ * 0.75 + rz * 0.25;
                        if (UpdateZone(st, R.Zone(st.RoomX, st.RoomZ), now)) changed = true;
                    }
                    st.RangeM = Math.Sqrt(anchor.Position.X * anchor.Position.X +
                                          anchor.Position.Y * anchor.Position.Y +
                                          anchor.Position.Z * anchor.Position.Z);

                    EstimateHeight(b, floor, planeOk);

                    if (st.Zone != "other") inRoom++;
                    if (zoneCount.ContainsKey(st.Zone)) zoneCount[st.Zone]++;

                    // --- engage / hand raised -------------------------------------------
                    // Rebuilt after false positives from a person typing at a desk: a hand
                    // resting on the keyboard was published as hand_raised every thirty
                    // seconds or so.
                    //
                    // Three things were wrong and all three are fixed here.
                    //
                    //   * The comparison was in CAMERA space. On a mount tilted steeply down,
                    //     camera +Y is not the room's up, and a hand nearer the sensor
                    //     than the head clears the head joint without ever leaving the desk.
                    //     Every comparison below is floor-relative height in metres now, the
                    //     same Height() the posture logic has always used.
                    //   * A high hand was the whole test. Nothing asked whether the hand had
                    //     ARRIVED there, whether the arm was really tracked rather than inferred
                    //     under a desk, or how it sat against a second joint on the same arm.
                    //     Those are gates now, and a candidate that fails one is written out as
                    //     [gesture-debug] with the reason instead of published.
                    //   * travel_m was never measured: the three raise call sites below passed
                    //     the literal 0 as the travel argument, so every hand_raised and
                    //     hand_raised_long ever emitted carried travel_m 0.00, the genuine ones
                    //     included. Only TrySwipe ever passed a real number. There is a real
                    //     measurement behind the field now (HandRaiseState.Rise), and the gate
                    //     that reads it is the one gate here with no history, so it is proved
                    //     by selftest/TravelProbe.cs against these exact functions before it is
                    //     trusted, and one config line turns it off.
                    double margin        = C.Num("hand_raise_margin_m", 0.20);
                    double aboveShoulder = C.Num("hand_raise_above_shoulder_m", 0.20);
                    double release       = C.Num("hand_raise_geom_release_m", 0.10);
                    double minRise       = C.Num("hand_raise_min_travel_m", 0.25);
                    int    riseWin       = C.Int("hand_raise_travel_window_ms", 2000);
                    string reqSet        = C.Str("hand_raise_required_joints", "hand+elbow");
                    double minReqFrac    = C.Num("hand_raise_min_tracked_frac", 0.50);
                    bool   suppressDesk  = C.Flag("gesture_suppress_seated_desk", true);
                    double deskExtra     = C.Num("desk_seated_extra_margin_m", 0.35);

                    double headM = Height(head.Position, floor, floorOk, sensorH);

                    // Seated at the desk is the posture that produced the false positives, and
                    // from a high mount it is also where the view of the head joint is worst, so
                    // it pays a toll on top of the normal margin instead of being trusted.
                    bool deskSeated = suppressDesk && st.Posture == "seated" && st.Zone == "desk";
                    double effMargin = margin + (deskSeated ? deskExtra : 0.0);

                    EvalHand(st.RaiseR, hr, b.Joints[JointType.ElbowRight],
                             b.Joints[JointType.ShoulderRight], head, floor, floorOk, sensorH,
                             headM, margin, effMargin, aboveShoulder, release, minRise, riseWin,
                             reqSet, minReqFrac, deskSeated, now);
                    EvalHand(st.RaiseL, hl, b.Joints[JointType.ElbowLeft],
                             b.Joints[JointType.ShoulderLeft], head, floor, floorOk, sensorH,
                             headM, margin, effMargin, aboveShoulder, release, minRise, riseWin,
                             reqSet, minReqFrac, deskSeated, now);

                    bool rUp = st.RaiseR.Up;
                    bool lUp = st.RaiseL.Up;

                    // A hand that cleared the bare head margin but was stopped by one of the new
                    // gates is exactly what the log needs to show when the gates are tuned.
                    if (st.RaiseR.Base && !st.RaiseR.Up)
                        GestureDebug(st, st.RaiseR, "right", headM, effMargin, minRise,
                                     aboveShoulder, deskSeated, now);
                    else if (st.RaiseL.Base && !st.RaiseL.Up)
                        GestureDebug(st, st.RaiseL, "left", headM, effMargin, minRise,
                                     aboveShoulder, deskSeated, now);

                    st.RightRaisedSince = Latch(st.RightRaisedSince, rUp, now);
                    st.LeftRaisedSince  = Latch(st.LeftRaisedSince,  lUp, now);

                    int raiseHold = C.Int("hand_raise_hold_ms", 500);
                    int longHold  = C.Int("hand_raise_long_hold_ms", 2000);
                    int bothHold  = C.Int("hands_up_hold_ms", 1500);

                    // both hands up first, so a two-hand stretch never registers as a one-hand raise
                    bool both = rUp && lUp;
                    st.BothUpSince = Latch(st.BothUpSince, both, now);
                    if (!both) st.BothUpFired = false;

                    if (both && st.BothUpSince > 0 && now - st.BothUpSince >= bothHold && !st.BothUpFired)
                    {
                        st.BothUpFired = true;
                        // The weaker hand speaks for the pair, on both numbers.
                        HandRaiseState weak =
                            RaiseConfidence(st.RaiseR, headM, effMargin, minRise) <=
                            RaiseConfidence(st.RaiseL, headM, effMargin, minRise)
                            ? st.RaiseR : st.RaiseL;
                        FireGesture(st, "hands_up", "both", weak.Conf, now - st.BothUpSince,
                                    Math.Min(st.RaiseR.Rise, st.RaiseL.Rise), now, weak);
                    }

                    if (!rUp && !lUp) { st.RaiseFired = false; st.LongRaiseFired = false; }

                    string thisHand = both ? "both" : (rUp ? "right" : (lUp ? "left" : "none"));
                    st.HandUp = thisHand;
                    if (thisHand != "none") { anyHand = true; handWhich = thisHand; }

                    if (!both && !st.RaiseFired)
                    {
                        long since = rUp ? st.RightRaisedSince : (lUp ? st.LeftRaisedSince : 0);
                        string hand = rUp ? "right" : "left";
                        if (since > 0 && now - since >= raiseHold)
                        {
                            HandRaiseState hs = rUp ? st.RaiseR : st.RaiseL;
                            st.RaiseFired = true;
                            double conf = RaiseConfidence(hs, headM, effMargin, minRise);
                            FireGesture(st, "hand_raised", hand, conf, now - since, hs.Rise, now, hs);
                            _engaged = st.Slot;
                            _engagedUntil = now + C.Int("engage_timeout_ms", 6000);
                            changed = true;
                        }
                    }

                    // The deliberate two-second hold, separate from the half-second clutch, so
                    // an automation can hang off a deliberate raise without stealing the clutch.
                    if (!both && !st.LongRaiseFired)
                    {
                        long since = rUp ? st.RightRaisedSince : (lUp ? st.LeftRaisedSince : 0);
                        string hand = rUp ? "right" : "left";
                        if (since > 0 && now - since >= longHold)
                        {
                            HandRaiseState hs = rUp ? st.RaiseR : st.RaiseL;
                            st.LongRaiseFired = true;
                            double conf = RaiseConfidence(hs, headM, effMargin, minRise);
                            FireGesture(st, "hand_raised_long", hand, conf, now - since, hs.Rise, now, hs);
                            _engaged = st.Slot;
                            _engagedUntil = now + C.Int("engage_timeout_ms", 6000);
                            changed = true;
                        }
                    }

                    // --- swipes ---------------------------------------------------------
                    Push(st.Right, hr, now);
                    Push(st.Left, hl, now);

                    bool needEngage = C.Flag("require_engage", true);
                    bool maySwipe = !needEngage || (_engaged == st.Slot && now < _engagedUntil);
                    if (maySwipe && now - st.LastSwipe >= C.Int("swipe_cooldown_ms", 1500))
                    {
                        // Only look at a hand that is in the working box: above the mid-spine
                        // and not above the head. Arms hanging or scratching a scalp are out.
                        TrySwipe(st, st.Right, "right", hr, head, spine, now);
                        TrySwipe(st, st.Left, "left", hl, head, spine, now);
                    }

                    postures.Add(string.Format(CultureInfo.InvariantCulture,
                        "{{\"body\":\"{0}\",\"posture\":\"{1}\",\"zone\":\"{2}\",\"head_m\":{3:F2}," +
                        "\"x\":{4:F2},\"z\":{5:F2},\"range_m\":{6:F2},\"hand\":\"{7}\"}}",
                        st.Slot, st.Posture, st.Zone, st.HeadHeightEma,
                        double.IsNaN(st.RoomX) ? 0.0 : st.RoomX,
                        double.IsNaN(st.RoomZ) ? 0.0 : st.RoomZ,
                        double.IsNaN(st.RangeM) ? 0.0 : st.RangeM, st.HandUp));
                }

                if (_jointsUdp != null) SendJoints(frame, floor, floorOk, now);

                Reap(now);

                if (_engaged != "none" && now >= _engagedUntil) { _engaged = "none"; changed = true; }

                int minGap = C.Int("state_min_interval_ms", 1000);
                int hb = C.Int("heartbeat_s", 10) * 1000;
                bool beat = now - _lastHeartbeat >= hb;

                if ((changed && now - _lastStatePost >= minGap) || beat)
                {
                    PostState(count, inRoom, phantoms, postures, zoneCount, anyHand, handWhich,
                              floorOk, beat ? "heartbeat" : "change", now);
                    _lastStatePost = now;
                    if (beat) { _lastHeartbeat = now; WriteHeartbeat(count, inRoom, phantoms, now); }
                }
            }
        }

        // -------------------------------------------------------------- joint side channel

        // Optional joint stream. One small UDP datagram per tracked body
        // per frame (one per body so a datagram stays under one Ethernet frame), carrying the
        // upper-body joints in ROOM coordinates: [x, h, z, s] with x and z in the room frame,
        // h the height above the floor in metres, and s the SDK tracking state (2 tracked,
        // 1 inferred, 0 not tracked). When nobody is tracked, one idle datagram a second, so
        // the listener can tell "nobody" from "the feed is down".
        //
        // It reuses Room.ToRoom, so a joint lands on the same map as bodies_detail. It reads
        // BodyState (slot, zone, posture, phantom) but never writes it, and every line is
        // inside a try/catch: a failure here can cost a datagram, never a body frame.
        private static readonly JointType[] _jointSet = new JointType[] {
            JointType.Head, JointType.Neck, JointType.SpineShoulder, JointType.SpineMid, JointType.SpineBase,
            JointType.ShoulderLeft, JointType.ElbowLeft, JointType.WristLeft, JointType.HandLeft,
            JointType.HandTipLeft, JointType.ThumbLeft,
            JointType.ShoulderRight, JointType.ElbowRight, JointType.WristRight, JointType.HandRight,
            JointType.HandTipRight, JointType.ThumbRight };
        private static readonly string[] _jointKey = new string[] {
            "head", "neck", "ssh", "smid", "sbase",
            "shl", "ell", "wrl", "hal", "tipl", "thl",
            "shr", "elr", "wrr", "har", "tipr", "thr" };

        private static string HandStateKey(HandState h)
        {
            if (h == HandState.Open) return "open";
            if (h == HandState.Closed) return "closed";
            if (h == HandState.Lasso) return "lasso";
            if (h == HandState.NotTracked) return "nt";
            return "unk";
        }

        private static void SendJoints(BodyFrame frame, Vector4 floor, bool floorOk, long now)
        {
            try
            {
                _jointsFrame++;
                if (_jointsFrame % _jointsEvery != 0) return;

                int n = 0;
                foreach (Body b in _bodies) if (b != null && b.IsTracked) n++;

                double rt = frame.RelativeTime.TotalMilliseconds;
                double tilt = double.IsNaN(R.MeasuredTiltDeg) ? R.TiltDeg : R.MeasuredTiltDeg;

                if (n == 0)
                {
                    if (now - _jointsLastIdle < 1000) return;
                    _jointsLastIdle = now;
                    _jointsSeq++;
                    string idle = string.Format(CultureInfo.InvariantCulture,
                        "{{\"k\":\"kj\",\"seq\":{0},\"ms\":{1},\"rt\":{2:F1},\"n\":0,\"fps\":{3:F1}," +
                        "\"floor_ok\":{4},\"tilt\":{5:F1}",
                        _jointsSeq, now, rt, _fps, (floorOk ? "true" : "false"), tilt) + "}";
                    byte[] ib = Encoding.UTF8.GetBytes(idle);
                    _jointsUdp.Send(ib, ib.Length, _jointsEp);
                    return;
                }

                _jointsSeq++;
                int i = 0;
                foreach (Body b in _bodies)
                {
                    if (b == null || !b.IsTracked) continue;

                    BodyState st;
                    bool known = _tracked.TryGetValue(b.TrackingId, out st);

                    var sb = new StringBuilder(900);
                    sb.AppendFormat(CultureInfo.InvariantCulture,
                        "{{\"k\":\"kj\",\"seq\":{0},\"ms\":{1},\"rt\":{2:F1},\"n\":{3},\"i\":{4},\"fps\":{5:F1}," +
                        "\"floor_ok\":{6},\"tilt\":{7:F1},\"id\":\"{8}\",\"slot\":\"{9}\",\"phantom\":{10}," +
                        "\"zone\":\"{11}\",\"posture\":\"{12}\",\"hl\":\"{13}\",\"hlc\":{14},\"hr\":\"{15}\",\"hrc\":{16}," +
                        "\"clip\":{17},\"j\":{{",
                        _jointsSeq, now, rt, n, i, _fps,
                        (floorOk ? "true" : "false"), tilt, b.TrackingId,
                        known ? st.Slot : "b?", (known && st.Phantom ? "true" : "false"),
                        known ? Esc(st.Zone) : "unknown", known ? Esc(st.Posture) : "unknown",
                        HandStateKey(b.HandLeftState), (b.HandLeftConfidence == TrackingConfidence.High ? 1 : 0),
                        HandStateKey(b.HandRightState), (b.HandRightConfidence == TrackingConfidence.High ? 1 : 0),
                        (int)b.ClippedEdges);

                    bool first = true;
                    for (int k = 0; k < _jointSet.Length; k++)
                    {
                        Joint j = b.Joints[_jointSet[k]];
                        double x, z, h;
                        R.ToRoom(j.Position, floor, floorOk, out x, out z, out h);
                        if (double.IsNaN(x) || double.IsNaN(z) || double.IsNaN(h) ||
                            double.IsInfinity(x) || double.IsInfinity(z) || double.IsInfinity(h)) continue;
                        if (!first) sb.Append(',');
                        first = false;
                        sb.AppendFormat(CultureInfo.InvariantCulture, "\"{0}\":[{1:F3},{2:F3},{3:F3},{4}]",
                            _jointKey[k], x, h, z, (int)j.TrackingState);
                    }
                    sb.Append("}}");

                    byte[] buf = Encoding.UTF8.GetBytes(sb.ToString());
                    _jointsUdp.Send(buf, buf.Length, _jointsEp);
                    i++;
                }
            }
            catch (Exception ex)
            {
                // Say it once a minute at most; never let it reach the frame handler.
                if (now - _jointsErrLogged > 60000)
                {
                    _jointsErrLogged = now;
                    Console.Error.WriteLine("[kinect2ha] joints side channel: " + ex.Message);
                }
            }
        }

        // -------------------------------------------------------------- phantom filter

        // Added after a phantom body (hands never tracked, no movement at all) latched onto
        // something human-shaped for minutes and was counted as a person the entire time. It
        // vanished when the object was moved, which is the tell: the SDK had found a plausible
        // skeleton in an object, not a fault in the sensor.
        //
        // The rule: a tracked body counts as a person if its head joint has moved more than
        // phantom_move_m (0.15) inside the last phantom_still_ms (20 s), OR if it has ever had
        // a tracked hand state. Still that long with no hand ever tracked and it is a phantom.
        // Re-admitted the instant it moves, because the trail is re-measured every frame.
        //
        // Three deliberate choices:
        //   * The first phantom_still_ms of a body's life are grace. Somebody who walks in and
        //     stands dead still is a person until the window has actually elapsed. A coat rack
        //     costs one wrong count for 20 seconds, once; a person deleted on arrival costs a
        //     dark room.
        //   * Movement is the DIAGONAL OF THE TRAIL'S BOUNDING BOX, not the distance from where
        //     the head is now. Someone who leans out and back inside the window has moved;
        //     measured against the current position alone that reads as perfectly still.
        //   * The trail is decimated to one sample per 200 ms. 100 samples covers 20 s, the
        //     extent is O(n) per frame, and nothing here allocates per frame in a hot loop.
        //
        // This filter only ever REMOVES a body from the published facts. It cannot invent one,
        // and it touches no rate limit and no availability topic.
        private static bool UpdatePhantom(BodyState st, Body b, Joint head, long now, ref bool changed)
        {
            int win = C.Int("phantom_still_ms", 20000);
            double need = C.Num("phantom_move_m", 0.15);

            if (!st.HandEverTracked && HandIsTracked(b)) st.HandEverTracked = true;

            if (head.TrackingState != TrackingState.NotTracked &&
                (st.Head.Count == 0 || now - st.Head[st.Head.Count - 1].Ticks >= 200))
            {
                Sample s = new Sample();
                s.Ticks = now;
                s.X = head.Position.X;
                s.Y = head.Position.Y;
                s.Z = head.Position.Z;
                st.Head.Add(s);
            }
            while (st.Head.Count > 0 && now - st.Head[0].Ticks > win) st.Head.RemoveAt(0);

            double extent = TrailExtent(st.Head);
            bool moved = extent > need;
            bool mature = now - st.FirstSeen >= win;
            bool phantom = mature && !moved && !st.HandEverTracked && st.Zone != "bed"; // never demote a body in the bed zone: a sleeper is still, with no hand tracked

            if (phantom != st.Phantom)
            {
                st.Phantom = phantom;
                changed = true;

                if (phantom)
                {
                    // Silence everything that could speak for it later. A latched raise left
                    // sitting here would fire the moment the body is re-admitted, carrying a
                    // twenty-second hold and a confidence of 1.0.
                    st.RightRaisedSince = 0;
                    st.LeftRaisedSince = 0;
                    st.BothUpSince = 0;
                    st.RaiseFired = false;
                    st.LongRaiseFired = false;
                    st.BothUpFired = false;
                    st.HandUp = "none";
                    st.Right.Clear();
                    st.Left.Clear();
                    st.RaiseR.Reset();
                    st.RaiseL.Reset();
                    if (_engaged == st.Slot) _engaged = "none";
                }

                string j = string.Format(CultureInfo.InvariantCulture,
                    "{{\"body\":\"{0}\",\"phantom\":{1},\"reason\":\"{2}\",\"move_m\":{3:F2}," +
                    "\"age_s\":{4},\"head_m\":{5:F2},\"zone\":\"{6}\",\"x\":{7:F2},\"z\":{8:F2}," +
                    "\"hand_ever\":{9},\"ts\":\"{10}\"}}",
                    st.Slot, (phantom ? "true" : "false"),
                    (phantom ? "still_no_hand" : (st.HandEverTracked ? "hand_tracked" : "moved")),
                    extent, (now - st.FirstSeen) / 1000,
                    double.IsNaN(st.HeadHeightEma) ? 0.0 : st.HeadHeightEma, st.Zone,
                    double.IsNaN(st.RoomX) ? 0.0 : st.RoomX,
                    double.IsNaN(st.RoomZ) ? 0.0 : st.RoomZ,
                    (st.HandEverTracked ? "true" : "false"), Stamp());
                Console.WriteLine("[phantom] " + j);
                Log("phantom", j);
            }

            return phantom;
        }

        // What counts as "a tracked hand state". HandState is the SDK's own answer: Open,
        // Closed and Lasso mean the hand classifier locked on, Unknown and NotTracked mean it
        // did not. A fully Tracked hand JOINT counts too - Inferred does not - because a real
        // person with both hands on a keyboard under a desk edge still reads Tracked on one
        // of them often enough to matter. Being generous here
        // costs one wrong count for 20 seconds; being strict costs deleting a person who sat
        // still to read.
        private static bool HandIsTracked(Body b)
        {
            if (b.HandRightState == HandState.Open || b.HandRightState == HandState.Closed ||
                b.HandRightState == HandState.Lasso) return true;
            if (b.HandLeftState == HandState.Open || b.HandLeftState == HandState.Closed ||
                b.HandLeftState == HandState.Lasso) return true;
            Joint jr = b.Joints[JointType.HandRight];
            Joint jl = b.Joints[JointType.HandLeft];
            return jr.TrackingState == TrackingState.Tracked || jl.TrackingState == TrackingState.Tracked;
        }

        // The diagonal of the trail's axis-aligned bounding box. It is an upper bound on every
        // pairwise distance in the window, so it errs towards calling a body a person, and it
        // is one pass instead of the n-squared the honest pairwise maximum would cost.
        private static double TrailExtent(List<Sample> buf)
        {
            if (buf.Count < 2) return 0.0;
            double x0 = buf[0].X, x1 = x0;
            double y0 = buf[0].Y, y1 = y0;
            double z0 = buf[0].Z, z1 = z0;
            for (int i = 1; i < buf.Count; i++)
            {
                Sample s = buf[i];
                if (s.X < x0) x0 = s.X; else if (s.X > x1) x1 = s.X;
                if (s.Y < y0) y0 = s.Y; else if (s.Y > y1) y1 = s.Y;
                if (s.Z < z0) z0 = s.Z; else if (s.Z > z1) z1 = s.Z;
            }
            double dx = x1 - x0, dy = y1 - y0, dz = z1 - z0;
            return Math.Sqrt(dx * dx + dy * dy + dz * dz);
        }

        // -------------------------------------------------------------- geometry

        private static double Height(CameraSpacePoint p, Vector4 floor, bool floorOk, double sensorH)
        {
            // With a valid floor plane this is the true height above the floor in metres.
            // Without one it degrades to "camera Y plus however high you told me the sensor is",
            // which is good enough for posture and bad for anything that matters, so the event
            // carries floor_ok and Home Assistant can refuse to act when it is false.
            if (floorOk) return floor.X * p.X + floor.Y * p.Y + floor.Z * p.Z + floor.W;
            double t = C.Num("room_sensor_tilt_deg", 0.0) * Math.PI / 180.0;
            return sensorH + p.Y * Math.Cos(t) - p.Z * Math.Sin(t);
        }

        // The mount height, measured rather than declared. Feet stand on the floor, so the
        // lowest FIRMLY tracked ankle says how far the sensor is above it: height above floor
        // is n.p + W, an ankle is about 4 cm up, so W = 0.04 - n.p. Inferred joints are refused
        // because an inferred foot is the tracker guessing where a leg went under a desk.
        //
        // This is published as est_h_m and nothing acts on it. It exists so the config's
        // sensor_height_m can be corrected against the room instead of against a memory.
        private static void EstimateHeight(Body b, Vector4 floor, bool planeOk)
        {
            if (!planeOk) return;
            var feet = new JointType[] { JointType.FootLeft, JointType.FootRight,
                                         JointType.AnkleLeft, JointType.AnkleRight };
            double lowest = double.NaN;
            foreach (JointType jt in feet)
            {
                Joint j = b.Joints[jt];
                if (j.TrackingState != TrackingState.Tracked) continue;
                double d = floor.X * j.Position.X + floor.Y * j.Position.Y + floor.Z * j.Position.Z;
                if (double.IsNaN(lowest) || d < lowest) lowest = d;
            }
            if (double.IsNaN(lowest)) return;
            double est = 0.04 - lowest;
            if (est < 0.5 || est > 3.5) return;          // a plausibility band, not a filter
            _estH = double.IsNaN(_estH) ? est : _estH * 0.95 + est * 0.05;
        }

        private static long Latch(long since, bool active, long now)
        {
            if (!active) return 0;
            return since == 0 ? now : since;
        }

        // -------------------------------------------------------------- hand raise gates

        // Everything one hand needs, decided in one place. Nothing here publishes; the caller
        // reads hs.Up.
        //
        // ROUND 2. Round 1 required hand, elbow, shoulder and head to read
        // TrackingState.Tracked on every frame of the hold. That refused 141 candidates out of
        // 141, including a deliberate hand raise, and emitted no gesture at all in the 27
        // minutes it ran. The measurement that proves why:
        //
        //     population                      shoulder Tracked   elbow Tracked
        //     eight minutes of typing              92 of 97        92 of 97
        //     a real raise                          0 of 14         4 of 14
        //
        // The Kinect v2 skeleton is fitted for a front-facing body. The test sensor looked down
        // steeply from high up and behind the person, so head and shoulder come back Inferred
        // as a matter of course, and they come back Inferred WORSE the further away and the more
        // raised the arm. Requiring Tracked therefore selects FOR the desk false positives and
        // AGAINST the real gesture. It is not a strict version of the right idea, it is the
        // wrong sign.
        //
        // So: joint quality is a required SET (hand_raise_required_joints) measured as a
        // FRACTION of the hold (hand_raise_min_tracked_frac), never a per-frame veto, and the
        // head and shoulder states are a confidence bonus that can only add. What actually
        // separates the two populations is travel, and only travel:
        //
        //     travel_m   typing: 0.00 on 97 of 97 candidates
        //                raise : 0.15 to 0.38, peak 0.38
        //     above_head typing: 0.20 to 0.30      raise: 0.20 to 0.31   (identical, useless)
        //     above_shld typing: -0.01 to 0.48     raise: 0.27 to 0.46   (overlapping, useless)
        //
        // The head and shoulder margins are kept as sanity checks and as the frame that lets
        // travel be measured at all. They are not discriminators and are not described as such.
        private static void EvalHand(HandRaiseState hs, Joint h, Joint e, Joint s, Joint head,
                                     Vector4 floor, bool floorOk, double sensorH, double headM,
                                     double margin, double effMargin, double aboveShoulder,
                                     double release, double minRise, int riseWin,
                                     string reqSet, double minReqFrac, bool deskSeated, long now)
        {
            hs.H = h; hs.E = e; hs.S = s;
            hs.HeadTs = head.TrackingState;

            hs.HeightM = h.TrackingState == TrackingState.NotTracked
                       ? double.NaN : Height(h.Position, floor, floorOk, sensorH);
            hs.ShoulderM = s.TrackingState == TrackingState.NotTracked
                         ? double.NaN : Height(s.Position, floor, floorOk, sensorH);

            PushHeight(hs.Trail, hs.HeightM, now, riseWin);

            hs.Usable = FrameUsable(reqSet, h, e, s, head);
            hs.Clean = h.TrackingState == TrackingState.Tracked &&
                       e.TrackingState == TrackingState.Tracked &&
                       s.TrackingState == TrackingState.Tracked &&
                       head.TrackingState == TrackingState.Tracked;

            // Hysteresis, added in round 2. Enter on the configured thresholds, hold until the
            // hand falls `release` below them. During a real raise above_head sat at 0.20 to
            // 0.31 against a 0.20 threshold, so the bare comparison chattered, and every chatter
            // reset the travel measurement to zero: hold_frames read 0 on 4 of the 14 sampled
            // frames and travel_m read 0.00 on exactly those. Hysteresis is what lets a real
            // climb stay measured long enough to clear its own gate.
            double headNeed = hs.Geom ? effMargin - release : effMargin;
            double shldNeed = hs.Geom ? aboveShoulder - release : aboveShoulder;

            hs.Base = !double.IsNaN(hs.HeightM) && hs.HeightM >= headM + margin;

            bool geom = !double.IsNaN(hs.HeightM) && !double.IsNaN(hs.ShoulderM) &&
                        hs.HeightM >= headM + headNeed &&
                        hs.HeightM >= hs.ShoulderM + shldNeed;

            if (!geom)
            {
                hs.Geom = false;
                hs.Rise = 0.0;
                hs.HoldFrames = 0; hs.HoldClean = 0;
                hs.ReqFrames = 0; hs.ShldFrames = 0; hs.HeadFrames = 0;
                hs.ReqFrac = 0.0;
            }
            else
            {
                hs.Geom = true;
                double inst = RiseOver(hs.Trail);
                if (inst > hs.Rise) hs.Rise = inst;
                hs.HoldFrames++;
                if (hs.Clean) hs.HoldClean++;
                if (hs.Usable) hs.ReqFrames++;
                if (s.TrackingState == TrackingState.Tracked) hs.ShldFrames++;
                if (head.TrackingState == TrackingState.Tracked) hs.HeadFrames++;
                hs.ReqFrac = (double)hs.ReqFrames / hs.HoldFrames;
            }

            hs.Up = hs.Geom && hs.Rise + 1e-9 >= minRise && hs.ReqFrac + 1e-9 >= minReqFrac;

            // Round 1 reported only the FIRST gate that failed, which is why all 141 lines read
            // "joints_not_tracked" and hid everything behind it. Report every failing gate.
            // Built only for a candidate, so this allocates nothing on an ordinary frame.
            if (hs.Base && !hs.Up)
            {
                var sb = new StringBuilder(48);
                if (double.IsNaN(hs.HeightM)) Add(sb, "hand_not_tracked");
                if (double.IsNaN(hs.ShoulderM)) Add(sb, "shoulder_not_tracked");
                if (!double.IsNaN(hs.HeightM) && !double.IsNaN(hs.ShoulderM) &&
                    hs.HeightM < hs.ShoulderM + shldNeed) Add(sb, "below_shoulder");
                if (!double.IsNaN(hs.HeightM) && hs.HeightM < headM + headNeed)
                    Add(sb, deskSeated ? "seated_desk_margin" : "below_head_margin");
                if (hs.Geom && hs.Rise + 1e-9 < minRise) Add(sb, "no_travel");
                if (hs.Geom && hs.ReqFrac + 1e-9 < minReqFrac) Add(sb, "joints_below_frac");
                hs.Reason = sb.Length == 0 ? "unknown" : sb.ToString();
            }
            else hs.Reason = "";
        }

        private static void Add(StringBuilder sb, string s)
        {
            if (sb.Length > 0) sb.Append('+');
            sb.Append(s);
        }

        // Which joints must be usable before a frame counts towards the raise.
        //   hand        the hand joint itself must be Tracked
        //   hand+elbow  hand Tracked, or hand Inferred with a Tracked elbow   (default)
        //   all         hand, elbow, shoulder and head all Tracked            (round 1)
        // NotTracked on the hand is refused under every setting: there is no position to use.
        private static bool FrameUsable(string set, Joint h, Joint e, Joint s, Joint head)
        {
            if (h.TrackingState == TrackingState.NotTracked) return false;
            if (set == "all")
                return h.TrackingState == TrackingState.Tracked &&
                       e.TrackingState == TrackingState.Tracked &&
                       s.TrackingState == TrackingState.Tracked &&
                       head.TrackingState == TrackingState.Tracked;
            if (set == "hand")
                return h.TrackingState == TrackingState.Tracked;
            return h.TrackingState == TrackingState.Tracked ||
                   e.TrackingState == TrackingState.Tracked;
        }

        // A trail of one hand's floor-relative height. NaN is not a height and is not recorded,
        // so a hand that blinks into existence already high claims no travel at all.
        internal static void PushHeight(List<Sample> buf, double h, long now, int win)
        {
            if (!double.IsNaN(h))
            {
                Sample s = new Sample();
                s.Ticks = now;
                s.Y = h;
                buf.Add(s);
            }
            while (buf.Count > 0 && now - buf[0].Ticks > win) buf.RemoveAt(0);
        }

        // How far the hand has climbed inside the window: where it is now, less the lowest it
        // got to. Two samples minimum, so a hand with no history claims nothing.
        internal static double RiseOver(List<Sample> buf)
        {
            if (buf.Count < 2) return 0.0;
            double lo = buf[0].Y;
            for (int i = 1; i < buf.Count; i++) if (buf[i].Y < lo) lo = buf[i].Y;
            return buf[buf.Count - 1].Y - lo;
        }

        private static double Clamp01(double v)
        {
            if (v < 0) return 0;
            if (v > 1) return 1;
            return v;
        }

        // Confidence built from what actually happened instead of from a floor.
        //
        // Round 1's number was replaced once already, and round 2 reweights it against the two
        // real populations now in the log rather than against a guess:
        //
        //   FAKE  eight minutes of typing at a desk, 97 candidates.
        //         travel 0.00 on all 97. required-joint frac about 1.00 (elbow and shoulder are
        //         Tracked at desk range). above_head 0.20 to 0.30 against a 0.55 seated-desk
        //         need, so the margin term is 0.
        //   REAL  one deliberate raise, 14 sampled candidates.
        //         travel peaks 0.38. required-joint frac 10 of 14 = 0.71. above_head 0.20 to
        //         0.31 against a 0.20 need. Shoulder Tracked 0 of 14, head Tracked 1 of 14.
        //
        // Weights, and why each is where it is:
        //   0.50 travel   the only term that actually separates the populations
        //   0.25 required the joint set that IS achievable here, as a fraction of the hold
        //   0.15 margin   weak; the two populations overlap on it almost exactly
        //   0.10 aux      shoulder and head Tracked. A BONUS, never a penalty: from the test mount
        //                 a real raise earns almost none of it, so it must not be able to take
        //                 the score below the floor. Round 1's mistake was letting a tracking
        //                 term multiply out to zero and sink everything with it.
        //
        // Result on the two populations: REAL lands 0.79, FAKE lands 0.40, and confidence_floor
        // sits at 0.60 between them. Both populations are one person on one mount.
        private static double RaiseConfidence(HandRaiseState hs, double headM, double effMargin,
                                              double minRise)
        {
            // 1.6x the gate rather than 2x: the gate is 0.25 and a real raise from across the test
            // room peaks near 0.38, so 0.40 is what "a full climb" means on the test mount.
            double refRise = minRise > 0 ? minRise * 1.6 : 0.40;
            hs.ConfTravel = Clamp01(hs.Rise / refRise);

            hs.ConfTracked = hs.ReqFrac;

            double excess = double.IsNaN(hs.HeightM) ? 0.0 : hs.HeightM - headM - effMargin;
            hs.ConfMargin = Clamp01(excess / 0.25);

            hs.ConfAux = hs.HoldFrames > 0
                       ? (0.5 * hs.ShldFrames + 0.5 * hs.HeadFrames) / hs.HoldFrames
                       : 0.0;

            hs.Conf = Clamp01(0.10 + 0.50 * hs.ConfTravel + 0.25 * hs.ConfTracked +
                                     0.15 * hs.ConfMargin + 0.10 * hs.ConfAux);
            return hs.Conf;
        }

        private static string Ts(TrackingState t)
        {
            return t == TrackingState.Tracked ? "tracked"
                 : (t == TrackingState.Inferred ? "inferred" : "not_tracked");
        }

        // NaN and infinity are not JSON. Every number that reaches a log line goes through here.
        private static double Fin(double v)
        {
            return double.IsNaN(v) || double.IsInfinity(v) ? 0.0 : v;
        }

        // One line per suppressed candidate, rate limited per body, so the next incident can be
        // read off the log instead of reconstructed from a live stream.
        private static void GestureDebug(BodyState st, HandRaiseState hs, string hand, double headM,
                                         double effMargin, double minRise, double aboveShoulder,
                                         bool deskSeated, long now)
        {
            RaiseConfidence(hs, headM, effMargin, minRise);

            GestureDebugRaw(st, now, hs.Reason, string.Format(CultureInfo.InvariantCulture,
                "{{\"candidate\":\"hand_raised\",\"body\":\"{0}\",\"hand\":\"{1}\",\"reason\":\"{2}\"," +
                "\"ts_hand\":\"{3}\",\"ts_elbow\":\"{4}\",\"ts_shoulder\":\"{5}\",\"ts_head\":\"{6}\"," +
                "\"travel_m\":{7:F2},\"travel_need_m\":{8:F2},\"hand_m\":{9:F2},\"head_m\":{10:F2}," +
                "\"above_head_m\":{11:F2},\"margin_need_m\":{12:F2},\"above_shoulder_m\":{13:F2}," +
                "\"shoulder_need_m\":{14:F2},\"hold_frames\":{15},\"trail\":{16}," +
                "\"usable\":{25},\"req_frac\":{26:F2}," +
                "\"conf_tracked\":{17:F2},\"conf_travel\":{18:F2},\"conf_margin\":{19:F2}," +
                "\"conf_aux\":{27:F2},\"confidence\":{20:F2},\"posture\":\"{21}\",\"zone\":\"{22}\"," +
                "\"seated_desk\":{23},\"ts\":\"{24}\"}}",
                st.Slot, hand, hs.Reason,
                Ts(hs.H.TrackingState), Ts(hs.E.TrackingState), Ts(hs.S.TrackingState), Ts(hs.HeadTs),
                Fin(hs.Rise), Fin(minRise), Fin(hs.HeightM), Fin(headM),
                Fin(hs.HeightM - headM), Fin(effMargin), Fin(hs.HeightM - hs.ShoulderM),
                Fin(aboveShoulder), hs.HoldFrames, hs.Trail.Count,
                Fin(hs.ConfTracked), Fin(hs.ConfTravel), Fin(hs.ConfMargin), Fin(hs.Conf),
                st.Posture, st.Zone, (deskSeated ? "true" : "false"), Stamp(),
                (hs.Usable ? "true" : "false"), Fin(hs.ReqFrac), Fin(hs.ConfAux)));
        }

        // Rate limited per body, but a CHANGE of reason always gets through. Round 1 sampled
        // one line every two seconds, which turned a 40-second hand raise into 14 frames and
        // hid the transitions that mattered. A hard 250 ms floor stops a flapping reason from
        // becoming a flood.
        private static void GestureDebugRaw(BodyState st, long now, string reason, string json)
        {
            if (st.LastGestureDebug != 0 && now - st.LastGestureDebug < 250) return;
            bool changed = reason != null && reason != st.LastDebugReason;
            int gap = C.Int("gesture_debug_min_interval_ms", 2000);
            if (!changed && st.LastGestureDebug != 0 && now - st.LastGestureDebug < gap) return;
            st.LastGestureDebug = now;
            if (reason != null) st.LastDebugReason = reason;
            Console.WriteLine("[gesture-debug] " + json);
            Log("gesture-debug", json);
        }

        private static double Conf01(double v, double enter, double full)
        {
            if (full <= enter) return 1.0;
            double c = (v - enter) / (full - enter);
            if (c < 0) c = 0;
            if (c > 1) c = 1;
            return 0.6 + 0.4 * c;   // clearing the threshold at all is already 0.6
        }

        private static bool UpdatePosture(BodyState st, long now)
        {
            double stand = C.Num("stand_height_m", 1.35);
            double seat = C.Num("seat_height_m", 1.15);
            int hold = C.Int("posture_hold_ms", 1500);

            // Hysteresis by construction: the band between seat_height_m and stand_height_m is
            // "no opinion", so a slouch does not flap the posture back and forth.
            string want = st.Posture;
            if (st.HeadHeightEma >= stand) want = "standing";
            else if (st.HeadHeightEma <= seat) want = "seated";

            if (want == st.Posture) { st.PendingPosture = want; st.PendingSince = 0; return false; }

            if (want != st.PendingPosture) { st.PendingPosture = want; st.PendingSince = now; return false; }
            if (st.PendingSince == 0) { st.PendingSince = now; return false; }
            if (now - st.PendingSince < hold) return false;

            st.Posture = want;
            st.PendingSince = 0;
            return true;
        }

        // The same hold-before-you-publish discipline the posture gets. A pelvis sitting on a
        // zone boundary would otherwise announce desk-bed-desk-bed at 30 Hz.
        private static bool UpdateZone(BodyState st, string want, long now)
        {
            int hold = C.Int("zone_hold_ms", 1200);
            if (want == st.Zone) { st.PendingZone = want; st.ZoneSince = 0; return false; }
            if (want != st.PendingZone) { st.PendingZone = want; st.ZoneSince = now; return false; }
            if (st.ZoneSince == 0) { st.ZoneSince = now; return false; }
            if (now - st.ZoneSince < hold) return false;
            st.Zone = want;
            st.ZoneSince = 0;
            return true;
        }

        private static void Push(List<Sample> buf, Joint j, long now)
        {
            if (j.TrackingState == TrackingState.NotTracked) return;
            var s = new Sample();
            s.Ticks = now;
            s.X = j.Position.X;
            s.Y = j.Position.Y;
            s.Z = j.Position.Z;
            buf.Add(s);
            int win = 1200;
            while (buf.Count > 0 && now - buf[0].Ticks > win) buf.RemoveAt(0);
        }

        private static void TrySwipe(BodyState st, List<Sample> buf, string hand, Joint h, Joint head, Joint spine, long now)
        {
            if (buf.Count < 6) return;
            if (h.TrackingState == TrackingState.NotTracked) return;
            if (spine.TrackingState != TrackingState.NotTracked && h.Position.Y < spine.Position.Y) return;
            if (head.TrackingState != TrackingState.NotTracked && h.Position.Y > head.Position.Y + 0.25) return;

            int window = C.Int("swipe_window_ms", 600);
            int i0 = buf.Count - 1;
            while (i0 > 0 && now - buf[i0].Ticks < window) i0--;
            if (buf.Count - i0 < 5) return;

            Sample a = buf[i0];
            Sample b = buf[buf.Count - 1];
            double dt = (b.Ticks - a.Ticks) / 1000.0;
            if (dt < 0.10) return;

            double dx = b.X - a.X;
            double dy = b.Y - a.Y;

            double travel = C.Num("swipe_min_travel_m", 0.35);
            double cross = C.Num("swipe_max_cross_m", 0.20);
            double minSpeed = C.Num("swipe_min_speed_ms", 0.80);
            double monoNeed = C.Num("swipe_monotonic_frac", 0.80);

            string gesture = null;
            double primary = 0;

            // Kinect camera +X is the sensor's LEFT, which is the user's own right when
            // facing the sensor, so +dx is a swipe to the user's right. If it ever comes out
            // mirrored, flip swipe_invert in the config rather than editing this.
            bool invert = C.Flag("swipe_invert", false);
            double sdx = invert ? -dx : dx;

            if (Math.Abs(dx) >= travel && Math.Abs(dy) <= cross)
            {
                gesture = sdx > 0 ? "swipe_right" : "swipe_left";
                primary = Math.Abs(dx);
            }
            else if (Math.Abs(dy) >= travel && Math.Abs(dx) <= cross)
            {
                gesture = dy > 0 ? "swipe_up" : "swipe_down";
                primary = Math.Abs(dy);
            }
            if (gesture == null) return;

            if (primary / dt < minSpeed) return;

            // Monotonic enough to be a deliberate sweep and not a gesticulation.
            bool horizontal = gesture == "swipe_left" || gesture == "swipe_right";
            int agree = 0, steps = 0;
            for (int i = i0 + 1; i < buf.Count; i++)
            {
                double d = horizontal ? buf[i].X - buf[i - 1].X : buf[i].Y - buf[i - 1].Y;
                if (Math.Abs(d) < 0.002) continue;
                steps++;
                if ((d > 0) == ((horizontal ? dx : dy) > 0)) agree++;
            }
            if (steps == 0 || (double)agree / steps < monoNeed) return;

            double conf = Conf01(primary, travel, travel * 2.0);
            st.LastSwipe = now;
            buf.Clear();
            FireGesture(st, gesture, hand, conf, (long)(dt * 1000), primary, now, null);
        }

        // -------------------------------------------------------------- slots

        private static BodyState SlotFor(ulong id, long now)
        {
            BodyState st;
            if (_tracked.TryGetValue(id, out st)) return st;

            int free = -1;
            for (int i = 0; i < _slotUsed.Length; i++) if (!_slotUsed[i]) { free = i; break; }
            if (free < 0) free = 0;
            _slotUsed[free] = true;

            st = new BodyState();
            st.Slot = "b" + (free + 1);
            st.LastSeen = now;
            st.FirstSeen = now;
            _tracked[id] = st;
            return st;
        }

        private static void Reap(long now)
        {
            // Ephemeral identity only. A body that has not been seen for body_forget_ms stops
            // existing and its slot is recycled; nothing about a person is carried from one
            // visit to the next. Keep this short: the SDK hands out a fresh TrackingId when
            // somebody leaves and comes back, so a long window can exhaust the six slots with
            // ghosts of the same person.
            int forget = C.Int("body_forget_ms", 10000);
            var dead = new List<ulong>();
            foreach (var kv in _tracked) if (now - kv.Value.LastSeen > forget) dead.Add(kv.Key);
            foreach (ulong id in dead)
            {
                BodyState st = _tracked[id];
                int n;
                if (int.TryParse(st.Slot.Substring(1), out n) && n >= 1 && n <= _slotUsed.Length) _slotUsed[n - 1] = false;
                if (_engaged == st.Slot) _engaged = "none";
                _tracked.Remove(id);
            }
        }

        // -------------------------------------------------------------- emit

        private static string Esc(string s)
        {
            if (s == null) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (char c in s)
            {
                if (c == '"' || c == '\\') { sb.Append('\\'); sb.Append(c); }
                else if (c == '\n') sb.Append("\\n");
                else if (c == '\r') sb.Append("\\r");
                else if (c == '\t') sb.Append("\\t");
                else if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
                else sb.Append(c);
            }
            return sb.ToString();
        }

        private static string Stamp()
        {
            return DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss.fffzzz", CultureInfo.InvariantCulture);
        }

        // hs carries the confidence split for a raise; swipes pass null and simply omit it.
        private static void FireGesture(BodyState st, string gesture, string hand, double conf,
                                        long durationMs, double travelM, long now,
                                        HandRaiseState hs)
        {
            bool clutch = gesture == "hand_raised" || gesture == "hand_raised_long";
            if (now - st.LastGesture < C.Int("gesture_cooldown_ms", 10000) && !clutch)
            {
                string cj = string.Format(CultureInfo.InvariantCulture,
                    "{{\"candidate\":\"{0}\",\"body\":\"{1}\",\"hand\":\"{2}\",\"reason\":\"cooldown\"," +
                    "\"confidence\":{3:F2},\"duration_ms\":{4},\"travel_m\":{5:F2}," +
                    "\"posture\":\"{6}\",\"zone\":\"{7}\",\"ts\":\"{8}\"}}",
                    Esc(gesture), st.Slot, hand, Fin(conf), durationMs, Fin(travelM),
                    st.Posture, st.Zone, Stamp());
                Log("rejected", cj);
                GestureDebugRaw(st, now, "cooldown", cj);
                return;
            }

            double floorConf = C.Num("confidence_floor", 0.60);
            if (conf < floorConf)
            {
                string fj = string.Format(CultureInfo.InvariantCulture,
                    "{{\"candidate\":\"{0}\",\"body\":\"{1}\",\"hand\":\"{2}\",\"reason\":\"below_floor\"," +
                    "\"confidence\":{3:F2},\"floor\":{4:F2},\"duration_ms\":{5},\"travel_m\":{6:F2}," +
                    "\"posture\":\"{7}\",\"zone\":\"{8}\",\"ts\":\"{9}\"}}",
                    Esc(gesture), st.Slot, hand, Fin(conf), Fin(floorConf), durationMs,
                    Fin(travelM), st.Posture, st.Zone, Stamp());
                Log("rejected", fj);
                GestureDebugRaw(st, now, "below_floor", fj);
                return;
            }

            st.LastGesture = now;
            _seq++;

            // event_type is what the MQTT event platform keys on; gesture is kept beside it so
            // the REST lane and every existing automation reads the same word.
            // The confidence split rides along on a raise, so an accepted gesture is as
            // auditable after the fact as a refused one. Swipes carry no split and say so.
            string split = hs == null ? "" : string.Format(CultureInfo.InvariantCulture,
                "\"conf_tracked\":{0:F2},\"conf_travel\":{1:F2},\"conf_margin\":{2:F2}," +
                "\"conf_aux\":{3:F2},\"req_frac\":{4:F2},",
                Fin(hs.ConfTracked), Fin(hs.ConfTravel), Fin(hs.ConfMargin),
                Fin(hs.ConfAux), Fin(hs.ReqFrac));

            string json = string.Format(CultureInfo.InvariantCulture,
                "{{\"event_type\":\"{0}\",\"gesture\":\"{0}\",\"body\":\"{1}\",\"hand\":\"{2}\"," +
                "\"confidence\":{3:F2},{14}\"duration_ms\":{4},\"travel_m\":{5:F2},\"posture\":\"{6}\"," +
                "\"zone\":\"{7}\",\"x\":{8:F2},\"z\":{9:F2},\"engaged\":{10},\"seq\":{11}," +
                "\"ts\":\"{12}\",\"host\":\"{13}\",\"source\":\"kinect2ha\"}}",
                Esc(gesture), st.Slot, hand, Fin(conf), durationMs, Fin(travelM), st.Posture, st.Zone,
                double.IsNaN(st.RoomX) ? 0.0 : st.RoomX,
                double.IsNaN(st.RoomZ) ? 0.0 : st.RoomZ,
                (_engaged == st.Slot ? "true" : "false"), _seq, Stamp(), Esc(_hostName), split);

            Console.WriteLine("[gesture] " + json);
            Log("gesture", json);
            if (_useMqtt && Mq != null) Mq.Publish(_gestureTopic, json, false);
            if (_useRest && Ha != null) Ha.Post(_gestureEvent, json);
        }

        private static void PostState(int count, int inRoom, int phantoms, List<string> postures,
                                      Dictionary<string, int> zones, bool handUp, string hand,
                                      bool floorOk, string reason, long now)
        {
            _seq++;
            bool ok = (_useMqtt && Mq != null) ? Mq.Healthy : (Ha != null && Ha.Healthy);

            string json = string.Format(CultureInfo.InvariantCulture,
                "{{\"bodies\":{0},\"in_room\":{1},\"phantoms\":{23},\"engaged\":\"{2}\",\"bodies_detail\":[{3}]," +
                "\"zones\":{{\"desk\":{4},\"bed\":{5},\"door\":{6},\"mid\":{7},\"other\":{8}}}," +
                "\"hand_raised\":{9},\"hand\":\"{10}\",\"fps\":{11:F1},\"floor_ok\":{12}," +
                "\"tilt_deg\":{13:F1},\"sensor_h_m\":{14:F2},\"height_source\":\"{15}\",\"est_h_m\":{16:F2}," +
                "\"reason\":\"{17}\",\"link_ok\":{18},\"uptime_s\":{19},\"seq\":{20}," +
                "\"ts\":\"{21}\",\"host\":\"{22}\",\"source\":\"kinect2ha\"}}",
                count, inRoom, _engaged, string.Join(",", postures.ToArray()),
                zones["desk"], zones["bed"], zones["door"], zones["mid"], zones["other"],
                (handUp ? "true" : "false"), hand, _fps, (floorOk ? "true" : "false"),
                double.IsNaN(R.MeasuredTiltDeg) ? R.TiltDeg : R.MeasuredTiltDeg,
                double.IsNaN(R.MeasuredHeight) ? R.Sh : R.MeasuredHeight,
                _heightSource, double.IsNaN(_estH) ? 0.0 : _estH,
                reason, (ok ? "true" : "false"), (now - _started) / 1000,
                _seq, Stamp(), Esc(_hostName), phantoms);

            Log("state", json);
            if (_useMqtt && Mq != null) Mq.Publish(_stateTopic, json, true);
            if (_useRest && Ha != null) Ha.Post(_stateEvent, json);
        }

        private static void WriteHeartbeat(int count, int inRoom, int phantoms, long now)
        {
            try
            {
                int sent = Mq != null ? Mq.Sent : (Ha != null ? Ha.Sent : 0);
                int dropped = Mq != null ? Mq.Dropped : (Ha != null ? Ha.Dropped : 0);
                bool link = Mq != null ? Mq.Healthy : (Ha != null && Ha.Healthy);
                string j = string.Format(CultureInfo.InvariantCulture,
                    "{{\"pid\":{0},\"fps\":{1:F1},\"bodies\":{2},\"in_room\":{3},\"phantoms\":{10}," +
                    "\"sent\":{4},\"dropped\":{5},\"link_ok\":{6},\"dry_run\":{7},\"uptime_s\":{8},\"ts\":\"{9}\"}}",
                    System.Diagnostics.Process.GetCurrentProcess().Id, _fps, count, inRoom,
                    sent, dropped, (link ? "true" : "false"), (_dry ? "true" : "false"),
                    (now - _started) / 1000, Stamp(), phantoms);
                File.WriteAllText(_heartbeatFile, j);
                Console.WriteLine("[heartbeat] " + j);
            }
            catch { }
        }

        private static void Log(string kind, string json)
        {
            // The rehearsal log. Every gesture, accepted or rejected, with the reason.
            try
            {
                string f = Path.Combine(_logDir, "events-" + DateTime.Now.ToString("yyyy-MM-dd") + ".jsonl");
                File.AppendAllText(f, "{\"kind\":\"" + kind + "\",\"data\":" + json + "}" + Environment.NewLine);
            }
            catch { }
        }

        // -------------------------------------------------------------- discovery

        // MQTT discovery configs, retained, republished on every reconnect. The device block is
        // identical in each so Home Assistant files all of them under one device.
        private static void BuildDiscovery(MqttSink mq)
        {
            string prefix = C.Str("mqtt_discovery_prefix", "homeassistant").TrimEnd('/');
            string node = C.Str("mqtt_node_id", "kinect2ha");
            string dev = "\"dev\":{\"ids\":[\"kinect2ha\"],\"name\":\"Kinect\"," +
                         "\"mf\":\"Microsoft\",\"mdl\":\"Kinect for Windows v2\"," +
                         "\"sw\":\"kinect2ha 0.1.0\",\"sa\":\"" + Esc(C.Str("ha_area", "")) + "\"}";
            string avail = "\"avty_t\":\"" + _availTopic + "\",\"pl_avail\":\"online\",\"pl_not_avail\":\"offline\"";

            Add(mq, prefix, "sensor", node, "bodies",
                "{\"name\":\"Bodies\",\"uniq_id\":\"kinect2ha_bodies\",\"stat_t\":\"" + _stateTopic +
                "\",\"val_tpl\":\"{{ value_json.bodies }}\",\"json_attr_t\":\"" + _stateTopic +
                "\",\"stat_cla\":\"measurement\",\"ic\":\"mdi:account-group\"," + avail + "," + dev + "}");

            Add(mq, prefix, "sensor", node, "in_room",
                "{\"name\":\"Bodies in room\",\"uniq_id\":\"kinect2ha_in_room\",\"stat_t\":\"" + _stateTopic +
                "\",\"val_tpl\":\"{{ value_json.in_room }}\",\"stat_cla\":\"measurement\"," +
                "\"ic\":\"mdi:home-account\"," + avail + "," + dev + "}");

            Add(mq, prefix, "binary_sensor", node, "hand_raised",
                "{\"name\":\"Hand raised\",\"uniq_id\":\"kinect2ha_hand_raised\",\"stat_t\":\"" + _stateTopic +
                "\",\"val_tpl\":\"{{ 'ON' if value_json.hand_raised else 'OFF' }}\",\"json_attr_t\":\"" + _stateTopic +
                "\",\"ic\":\"mdi:hand-back-right\"," + avail + "," + dev + "}");

            Add(mq, prefix, "binary_sensor", node, "floor_locked",
                "{\"name\":\"Floor plane locked\",\"uniq_id\":\"kinect2ha_floor_locked\",\"stat_t\":\"" + _stateTopic +
                "\",\"val_tpl\":\"{{ 'ON' if value_json.floor_ok else 'OFF' }}\",\"ent_cat\":\"diagnostic\"," +
                "\"ic\":\"mdi:altimeter\"," + avail + "," + dev + "}");

            Add(mq, prefix, "sensor", node, "fps",
                "{\"name\":\"Frame rate\",\"uniq_id\":\"kinect2ha_fps\",\"stat_t\":\"" + _stateTopic +
                "\",\"val_tpl\":\"{{ value_json.fps }}\",\"unit_of_meas\":\"fps\",\"stat_cla\":\"measurement\"," +
                "\"ent_cat\":\"diagnostic\",\"ic\":\"mdi:speedometer\"," + avail + "," + dev + "}");

            Add(mq, prefix, "event", node, "gesture",
                "{\"name\":\"Gesture\",\"uniq_id\":\"kinect2ha_gesture\",\"stat_t\":\"" + _gestureTopic +
                "\",\"evt_typ\":[\"hand_raised\",\"hand_raised_long\",\"hands_up\",\"swipe_left\"," +
                "\"swipe_right\",\"swipe_up\",\"swipe_down\"],\"ic\":\"mdi:gesture-swipe\"," +
                avail + "," + dev + "}");
        }

        private static void Add(MqttSink mq, string prefix, string component, string node, string obj, string cfg)
        {
            mq.AddOnConnect(prefix + "/" + component + "/" + node + "/" + obj + "/config", cfg, true);
        }
    }
}
