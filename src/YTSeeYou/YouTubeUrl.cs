using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace YTSeeYou
{
    /// <summary>Validates YouTube links and spreads them over the requested number of tabs.</summary>
    public static class YouTubeUrl
    {
        private static readonly string[] Hosts = { "youtube.com", "youtube-nocookie.com", "youtu.be" };

        /// <summary>Accepts only YouTube links; "https://" may be omitted. The result is always https.</summary>
        public static bool TryNormalize(string text, out string url)
        {
            url = null;
            text = (text ?? "").Trim();
            if (text.Length == 0 || text.Any(char.IsWhiteSpace)) return false;
            if (!Regex.IsMatch(text, "^[a-zA-Z][a-zA-Z0-9+.-]*:(//|[^0-9])")) text = "https://" + text;

            if (!Uri.TryCreate(text, UriKind.Absolute, out Uri uri)) return false;
            if (uri.Scheme != Uri.UriSchemeHttps && uri.Scheme != Uri.UriSchemeHttp) return false;
            if (uri.UserInfo.Length > 0 || !uri.IsDefaultPort) return false;

            string host = uri.Host.ToLowerInvariant();
            if (!Hosts.Any(h => host == h || host.EndsWith("." + h, StringComparison.Ordinal))) return false;

            url = "https://" + host + uri.PathAndQuery + uri.Fragment;
            return true;
        }

        /// <summary>Reads one link per line, ignoring blank lines. Throws UserException for a bad line.</summary>
        public static List<string> ParseLines(string text)
        {
            var urls = new List<string>();
            foreach (string line in (text ?? "").Split('\n'))
            {
                if (line.Trim().Length == 0) continue;
                if (!TryNormalize(line, out string url))
                    throw new UserException("ลิงก์นี้ไม่ใช่ลิงก์ YouTube ที่ถูกต้อง:\n" + line.Trim());
                urls.Add(url);
            }
            if (urls.Count == 0) throw new UserException("กรุณาใส่ URL ของวิดีโอ YouTube");
            return urls;
        }

        /// <summary>Returns exactly tabCount links, cycling through urls in order.</summary>
        public static List<string> Distribute(IList<string> urls, int tabCount)
        {
            if (tabCount < urls.Count)
                throw new UserException($"ใส่ไว้ {urls.Count} ลิงก์ จึงต้องเปิดอย่างน้อย {urls.Count} แท็บ");
            return Enumerable.Range(0, tabCount).Select(i => urls[i % urls.Count]).ToList();
        }
    }

    /// <summary>An error whose message is written for the user and can be shown as is.</summary>
    public class UserException : Exception
    {
        public UserException(string message, Exception inner = null) : base(message, inner) { }
    }
}
