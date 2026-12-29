using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Xunit;

namespace YTSeeYou.Tests
{
    public class MarionetteClientTests
    {
        private const string Hello = "{\"applicationType\":\"gecko\",\"marionetteProtocol\":3}";
        private const string Thai = "สวัสดี 😀 é";

        [Fact]
        public void AcceptsProtocol3Greeting()
        {
            using var server = new FakeServer(s => Write(s, Hello));
            using var client = server.Connect();
            server.Finish();
        }

        [Theory]
        [InlineData("{\"applicationType\":\"gecko\",\"marionetteProtocol\":2}")]
        [InlineData("{\"applicationType\":\"gecko\"}")]
        [InlineData("[3]")]
        public void RejectsOtherGreetings(string greeting)
        {
            using var server = new FakeServer(s => Write(s, greeting));
            Assert.Throws<IOException>(() => server.Connect());
        }

        [Fact]
        public void FramesRequestsByByteCountAndNumbersThem()
        {
            var requests = new List<object[]>();
            using var server = new FakeServer(s =>
            {
                Write(s, Hello);
                for (int id = 1; id <= 2; id++)
                {
                    requests.Add(ReadRequest(s));
                    Write(s, $"[1,{id},null,{{\"value\":\"{Thai}\"}}]");
                }
            });
            using var client = server.Connect();

            Assert.Equal(Thai, client.Execute("return arguments[0];", Thai, true));
            client.Send("WebDriver:NewSession");
            server.Finish();

            // ReadRequest fails if the length prefix counted characters instead of bytes.
            Assert.Equal(new object[] { 0, 1, "WebDriver:ExecuteScript" }, Head(requests[0]));
            var parameters = (Dictionary<string, object>)requests[0][3];
            Assert.Equal("return arguments[0];", parameters["script"]);
            Assert.Equal(new object[] { Thai, true }, (object[])parameters["args"]);
            Assert.Equal(new object[] { 0, 2, "WebDriver:NewSession" }, Head(requests[1]));
            Assert.Empty((Dictionary<string, object>)requests[1][3]);
        }

        [Fact]
        public void ReassemblesRepliesSplitOverSmallWrites()
        {
            using var server = new FakeServer(s =>
            {
                WriteSlowly(s, Hello);
                ReadRequest(s);
                WriteSlowly(s, $"[1,1,null,{{\"value\":\"{Thai}\"}}]");
            });
            using var client = server.Connect();
            Assert.Equal(Thai, client.Execute("x"));
            server.Finish();
        }

        [Fact]
        public void ErrorReplyBecomesMarionetteExceptionAndConnectionStaysUsable()
        {
            using var server = new FakeServer(s =>
            {
                Write(s, Hello);
                ReadRequest(s);
                Write(s, "[1,1,{\"error\":\"no such window\",\"message\":\"gone\",\"stacktrace\":\"\"},null]");
                ReadRequest(s);
                Write(s, "[1,2,null,{\"value\":7}]");
            });
            using var client = server.Connect();
            var e = Assert.Throws<MarionetteException>(() => client.Send("x"));
            Assert.Equal("no such window", e.Code);
            Assert.Contains("gone", e.Message);
            Assert.Equal(7, client.Execute("x"));
            server.Finish();
        }

        [Theory]
        [InlineData("[1,2,null,{}]")] // another command's id
        [InlineData("[0,1,null,{}]")] // a request, not a reply
        [InlineData("[1,1,null]")]
        [InlineData("{}")]
        public void RejectsRepliesThatDoNotMatchTheRequest(string reply) =>
            Assert.Throws<IOException>(() => SendAndGet(Frame(reply)));

        [Theory]
        [InlineData(":{}")]
        [InlineData("abc:{}")]
        [InlineData("-5:hello")]
        [InlineData(" 2:{}")]
        [InlineData("16777217:")] // one byte over the 16 MiB limit
        [InlineData("99999999999:")]
        public void RejectsMalformedLength(string raw) =>
            Assert.Throws<IOException>(() => SendAndGet(Encoding.UTF8.GetBytes(raw)));

        [Theory]
        [InlineData("")]
        [InlineData("12")]
        [InlineData("50:[1,1,null")]
        public void ReportsConnectionClosedMidMessage(string raw) =>
            Assert.Throws<EndOfStreamException>(() => SendAndGet(Encoding.UTF8.GetBytes(raw)));

        [Theory]
        [InlineData(true, "")]
        [InlineData(false, "")]
        [InlineData(false, "50:[1,1,null")]
        public void TimesOutWhenTheBrowserStopsAnswering(bool duringGreeting, string partialReply)
        {
            using var done = new ManualResetEventSlim();
            using var server = new FakeServer(s =>
            {
                if (!duringGreeting)
                {
                    Write(s, Hello);
                    ReadRequest(s);
                    WriteRaw(s, Encoding.UTF8.GetBytes(partialReply));
                }
                done.Wait(10000);
            });
            var clock = Stopwatch.StartNew();
            IOException e;
            if (duringGreeting)
            {
                e = Assert.Throws<IOException>(() => server.Connect(300));
            }
            else
            {
                using var client = server.Connect();
                client.TimeoutMs = 300;
                e = Assert.Throws<IOException>(() => client.Send("x"));
            }
            done.Set();
            Assert.Equal(SocketError.TimedOut, Assert.IsType<SocketException>(e.InnerException).SocketErrorCode);
            Assert.InRange(clock.ElapsedMilliseconds, 200, 4000);
            server.Finish();
        }

        private static object SendAndGet(byte[] rawReply)
        {
            using var server = new FakeServer(s =>
            {
                Write(s, Hello);
                ReadRequest(s);
                WriteRaw(s, rawReply);
            });
            using var client = server.Connect();
            return client.Send("x");
        }

        private static object[] Head(object[] request) => new[] { request[0], request[1], request[2] };

        private static byte[] Frame(string json)
        {
            byte[] body = Encoding.UTF8.GetBytes(json);
            var packet = new List<byte>(Encoding.ASCII.GetBytes(body.Length + ":"));
            packet.AddRange(body);
            return packet.ToArray();
        }

        private static void Write(Stream s, string json) => WriteRaw(s, Frame(json));

        private static void WriteRaw(Stream s, byte[] bytes) => s.Write(bytes, 0, bytes.Length);

        private static void WriteSlowly(Stream s, string json)
        {
            byte[] packet = Frame(json);
            for (int i = 0; i < packet.Length; i += 3) // cuts through the length prefix and UTF-8 characters
            {
                s.Write(packet, i, Math.Min(3, packet.Length - i));
                Thread.Sleep(2);
            }
        }

        private static object[] ReadRequest(Stream s)
        {
            string digits = "";
            for (int b = s.ReadByte(); b != ':'; b = s.ReadByte())
            {
                Assert.InRange(b, '0', '9');
                digits += (char)b;
            }
            var body = new byte[int.Parse(digits)];
            for (int read = 0; read < body.Length;)
            {
                int n = s.Read(body, read, body.Length - read);
                Assert.NotEqual(0, n);
                read += n;
            }
            string json = new UTF8Encoding(false, true).GetString(body);
            var request = Assert.IsType<object[]>(new JavaScriptSerializer().DeserializeObject(json));
            Assert.Equal(4, request.Length);
            return request;
        }

        /// <summary>Accepts one connection on a free loopback port, runs the script on it, then closes it.</summary>
        private sealed class FakeServer : IDisposable
        {
            private readonly TcpListener _listener = new TcpListener(IPAddress.Loopback, 0);
            private readonly Task _task;

            public FakeServer(Action<NetworkStream> script)
            {
                _listener.Start();
                _task = Task.Run(() =>
                {
                    using var tcp = _listener.AcceptTcpClient();
                    tcp.NoDelay = true;
                    tcp.ReceiveTimeout = tcp.SendTimeout = 5000;
                    script(tcp.GetStream());
                });
            }

            public MarionetteClient Connect(int timeoutMs = 5000) =>
                new MarionetteClient(((IPEndPoint)_listener.LocalEndpoint).Port, timeoutMs);

            /// <summary>Waits for the script and rethrows anything that failed inside it.</summary>
            public void Finish()
            {
                Assert.True(Task.WhenAny(_task, Task.Delay(10000)).GetAwaiter().GetResult() == _task, "The fake server is stuck.");
                _task.GetAwaiter().GetResult();
            }

            public void Dispose() => _listener.Stop();
        }
    }
}
