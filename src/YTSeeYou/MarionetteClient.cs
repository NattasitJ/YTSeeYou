using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Web.Script.Serialization;

namespace YTSeeYou
{
    /// <summary>
    /// Minimal client for Marionette, Firefox's built-in control protocol: "length:json" messages over local TCP.
    /// </summary>
    public sealed class MarionetteClient : IDisposable
    {
        public const int DefaultPort = 2828;
        private const int MaxMessageBytes = 16 * 1024 * 1024;

        private readonly TcpClient _tcp;
        private readonly Stream _stream;
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer { MaxJsonLength = MaxMessageBytes };
        private int _lastId;

        public MarionetteClient(int port = DefaultPort, int timeoutMs = 60000)
        {
            _tcp = new TcpClient(AddressFamily.InterNetwork) { ReceiveTimeout = timeoutMs, SendTimeout = timeoutMs };
            try
            {
                _tcp.Connect(IPAddress.Loopback, port);
                _stream = _tcp.GetStream();
                var hello = _json.DeserializeObject(ReadMessage()) as Dictionary<string, object>;
                if (hello == null || !hello.TryGetValue("marionetteProtocol", out object version) || !3.Equals(version))
                    throw new IOException("Unexpected greeting on the Marionette port.");
            }
            catch
            {
                _tcp.Close();
                throw;
            }
        }

        public int TimeoutMs
        {
            set { _tcp.ReceiveTimeout = value; _tcp.SendTimeout = value; }
        }

        /// <summary>Sends one command and returns its result. Throws MarionetteException if the browser reports an error.</summary>
        public object Send(string command, object parameters = null)
        {
            int id = ++_lastId;
            byte[] body = Encoding.UTF8.GetBytes(_json.Serialize(
                new[] { 0, id, command, parameters ?? new Dictionary<string, object>() }));
            byte[] prefix = Encoding.ASCII.GetBytes(body.Length + ":");
            var packet = new byte[prefix.Length + body.Length];
            prefix.CopyTo(packet, 0);
            body.CopyTo(packet, prefix.Length);
            _stream.Write(packet, 0, packet.Length);

            var reply = _json.DeserializeObject(ReadMessage()) as object[];
            if (reply == null || reply.Length != 4 || !1.Equals(reply[0]) || !id.Equals(reply[1]))
                throw new IOException("Unexpected reply from Marionette.");
            if (reply[2] is Dictionary<string, object> error)
            {
                error.TryGetValue("error", out object code);
                error.TryGetValue("message", out object message);
                throw new MarionetteException(code as string, message as string);
            }
            return reply[3];
        }

        /// <summary>Runs a script in the current context and returns its return value.</summary>
        public object Execute(string script, params object[] args)
        {
            object result = Send("WebDriver:ExecuteScript",
                new Dictionary<string, object> { ["script"] = script, ["args"] = args });
            return result is Dictionary<string, object> d && d.TryGetValue("value", out object value) ? value : null;
        }

        private string ReadMessage()
        {
            int length = 0, digits = 0;
            for (int b = ReadByte(); b != ':'; b = ReadByte())
            {
                if (b < '0' || b > '9' || ++digits > 8) throw new IOException("Malformed Marionette message.");
                length = length * 10 + (b - '0');
            }
            if (digits == 0 || length > MaxMessageBytes) throw new IOException("Malformed Marionette message.");

            var body = new byte[length];
            for (int read = 0; read < length;)
            {
                int n = _stream.Read(body, read, length - read);
                if (n == 0) throw new EndOfStreamException("The browser closed the connection.");
                read += n;
            }
            return Encoding.UTF8.GetString(body);
        }

        private int ReadByte()
        {
            int b = _stream.ReadByte();
            if (b < 0) throw new EndOfStreamException("The browser closed the connection.");
            return b;
        }

        public void Dispose() => _tcp.Close();
    }

    public class MarionetteException : Exception
    {
        public string Code { get; }

        public MarionetteException(string code, string message) : base(code + ": " + message)
        {
            Code = code;
        }
    }
}
