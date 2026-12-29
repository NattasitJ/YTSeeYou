using System.Linq;
using Xunit;

namespace YTSeeYou.Tests
{
    public class YouTubeUrlTests
    {
        [Theory]
        [InlineData("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")]
        [InlineData("https://youtu.be/dQw4w9WgXcQ?t=42", "https://youtu.be/dQw4w9WgXcQ?t=42")]
        [InlineData("https://www.youtube.com/shorts/abc-_123", "https://www.youtube.com/shorts/abc-_123")]
        [InlineData("https://www.youtube.com/live/abc123?feature=share", "https://www.youtube.com/live/abc123?feature=share")]
        [InlineData("https://www.youtube.com/playlist?list=PL123", "https://www.youtube.com/playlist?list=PL123")]
        [InlineData("https://m.youtube.com/watch?v=a", "https://m.youtube.com/watch?v=a")]
        [InlineData("https://music.youtube.com/watch?v=a", "https://music.youtube.com/watch?v=a")]
        [InlineData("youtube.com/watch?v=a", "https://youtube.com/watch?v=a")]
        [InlineData("youtu.be/a", "https://youtu.be/a")]
        [InlineData("http://www.youtube.com/watch?v=a", "https://www.youtube.com/watch?v=a")]
        [InlineData("http://youtube.com:80/watch?v=a", "https://youtube.com/watch?v=a")]
        [InlineData("https://youtube.com:443/watch?v=a", "https://youtube.com/watch?v=a")]
        [InlineData("HTTPS://WWW.YouTube.COM/watch?v=AbC", "https://www.youtube.com/watch?v=AbC")]
        [InlineData("https://www.youtube.com/watch?v=a&list=b&t=1m2s#frag", "https://www.youtube.com/watch?v=a&list=b&t=1m2s#frag")]
        [InlineData("  https://youtu.be/a\t\r", "https://youtu.be/a")]
        [InlineData("https://www.youtube.com/redirect?q=https://example.com", "https://www.youtube.com/redirect?q=https://example.com")]
        [InlineData("www.youtube.com/redirect?q=https://example.com", "https://www.youtube.com/redirect?q=https://example.com")]
        public void Accepts(string input, string expected)
        {
            Assert.True(YouTubeUrl.TryNormalize(input, out string url));
            Assert.Equal(expected, url);
        }

        [Theory]
        [InlineData(null)]
        [InlineData("")]
        [InlineData(" \t\r\n")]
        [InlineData("hello")]
        [InlineData("https://")]
        [InlineData("https://vimeo.com/123")]
        [InlineData("https://youtube.com.evil.com/watch?v=a")]
        [InlineData("https://notyoutube.com/watch?v=a")]
        [InlineData("https://notyoutu.be/a")]
        [InlineData("https://evil.com/youtube.com")]
        [InlineData("https://evil.com?youtube.com")]
        [InlineData("https://evil.com#.youtube.com")]
        [InlineData(@"https://evil.com\.youtube.com")]
        [InlineData("https://youtube.com@evil.com")]
        [InlineData("youtube.com@evil.com")]
        [InlineData("https://user:pw@youtube.com/watch?v=a")]
        [InlineData("javascript:alert(1)")]
        [InlineData("javascript:alert(1)//youtube.com")]
        [InlineData("javascript://youtube.com/%0aalert(1)")]
        [InlineData("file:///C:/youtube.com")]
        [InlineData("file://youtube.com/a")]
        [InlineData("ftp://youtube.com/a")]
        [InlineData("https://youtube.com:8443/watch?v=a")]
        [InlineData("http://youtube.com:443/watch?v=a")]
        [InlineData("youtube.com:8080/watch?v=a")]
        [InlineData("https://youtube.com/watch?v=a b")]
        [InlineData("https://youtu.be/a https://youtu.be/b")]
        public void Rejects(string input)
        {
            Assert.False(YouTubeUrl.TryNormalize(input, out string url));
            Assert.Null(url);
        }

        [Fact]
        public void ParseLines_ReadsCrLfAndSkipsBlankLines() =>
            Assert.Equal(new[] { "https://youtu.be/a", "https://youtu.be/b", "https://youtu.be/a" },
                YouTubeUrl.ParseLines("\r\nyoutu.be/a\r\n\r\n  \t\r\n http://youtu.be/b \nhttps://youtu.be/a\r\n"));

        [Fact]
        public void ParseLines_NamesTheBadLine()
        {
            var e = Assert.Throws<UserException>(() => YouTubeUrl.ParseLines("youtu.be/a\r\nhttps://evil.com/x\r\nyoutu.be/b"));
            Assert.EndsWith("\nhttps://evil.com/x", e.Message);
        }

        [Theory]
        [InlineData(null)]
        [InlineData("")]
        [InlineData("\r\n  \r\n")]
        public void ParseLines_RequiresALink(string text) =>
            Assert.Throws<UserException>(() => YouTubeUrl.ParseLines(text));

        [Theory]
        [InlineData("a", 1, "a")]
        [InlineData("a", 3, "aaa")]
        [InlineData("abc", 3, "abc")]
        [InlineData("abc", 7, "abcabca")]
        public void Distribute_CyclesInOrder(string links, int tabs, string expected) =>
            Assert.Equal(expected, string.Concat(YouTubeUrl.Distribute(links.Select(c => c.ToString()).ToList(), tabs)));

        [Theory]
        [InlineData(2)]
        [InlineData(0)]
        [InlineData(-1)]
        public void Distribute_RejectsFewerTabsThanLinks(int tabs) =>
            Assert.Throws<UserException>(() => YouTubeUrl.Distribute(new[] { "a", "b", "c" }, tabs));
    }
}
