using System;
using System.IO;
using Xunit;

namespace YTSeeYou.Tests
{
    public sealed class TorBrowserInstallTests : IDisposable
    {
        private readonly string _dir = Path.Combine(Path.GetTempPath(), "YTSeeYou.Tests-" + Guid.NewGuid().ToString("N"));

        public TorBrowserInstallTests() => Directory.CreateDirectory(_dir);

        public void Dispose() => Directory.Delete(_dir, true);

        [Theory]
        [InlineData("firefox.exe", true, true)]
        [InlineData("FireFox.EXE", true, true)]
        [InlineData("firefox.exe", false, false)] // ordinary Firefox
        [InlineData("chrome.exe", true, false)]
        public void ChecksNameAndTorBrowserFolder(string name, bool torFolder, bool expected)
        {
            string exe = Path.Combine(_dir, name);
            File.WriteAllText(exe, "");
            if (torFolder) Directory.CreateDirectory(Path.Combine(_dir, "TorBrowser"));
            Assert.Equal(expected, TorBrowserInstall.IsValid(exe));
        }

        [Fact]
        public void RejectsMissingFileAndFolderNamedLikeIt()
        {
            string exe = Path.Combine(_dir, "firefox.exe");
            Directory.CreateDirectory(Path.Combine(_dir, "TorBrowser"));
            Assert.False(TorBrowserInstall.IsValid(exe));
            Directory.CreateDirectory(exe);
            Assert.False(TorBrowserInstall.IsValid(exe));
        }

        [Theory]
        [InlineData(null)]
        [InlineData("")]
        [InlineData("  ")]
        [InlineData("C:\\bad|<path>\\firefox.exe")]
        [InlineData("C:\\a:b\\firefox.exe")]
        public void RejectsUnusablePaths(string exe) => Assert.False(TorBrowserInstall.IsValid(exe));
    }
}
