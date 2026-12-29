using System;
using System.IO;

namespace YTSeeYou
{
    /// <summary>Remembers where Tor Browser is. Links are deliberately never saved.</summary>
    internal static class Settings
    {
        private static readonly string FilePath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "YTSeeYou", "tor-path.txt");

        public static string LoadTorPath()
        {
            try { return File.ReadAllText(FilePath).Trim(); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return null; }
        }

        public static void SaveTorPath(string path)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
                File.WriteAllText(FilePath, path);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                // Not essential: the user can pick the folder again next time.
            }
        }
    }
}
