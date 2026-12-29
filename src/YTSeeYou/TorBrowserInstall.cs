using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;

namespace YTSeeYou
{
    /// <summary>Finds and starts the Tor Browser installed on this computer.</summary>
    public static class TorBrowserInstall
    {
        /// <summary>True only for Tor Browser's firefox.exe, so ordinary Firefox is never used by mistake.</summary>
        public static bool IsValid(string exe)
        {
            try
            {
                return !string.IsNullOrWhiteSpace(exe)
                    && Path.GetFileName(exe).Equals("firefox.exe", StringComparison.OrdinalIgnoreCase)
                    && File.Exists(exe)
                    && Directory.Exists(Path.Combine(Path.GetDirectoryName(exe), "TorBrowser"));
            }
            catch (ArgumentException)
            {
                return false;
            }
        }

        public static string Find()
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            var roots = new List<string>
            {
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                Path.Combine(home, "Desktop"),
                Path.Combine(home, "Downloads"),
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
            };
            roots.AddRange(DriveInfo.GetDrives().Where(d => d.DriveType == DriveType.Fixed).Select(d => d.Name));
            return roots.Select(r => Path.Combine(r, "Tor Browser", "Browser", "firefox.exe")).FirstOrDefault(IsValid);
        }

        public static bool IsRunning(string exe)
        {
            string wanted = Path.GetFullPath(exe);
            bool found = false;
            foreach (Process process in Process.GetProcessesByName("firefox"))
            {
                using (process)
                {
                    try
                    {
                        found |= wanted.Equals(process.MainModule.FileName, StringComparison.OrdinalIgnoreCase);
                    }
                    catch (Exception e) when (e is System.ComponentModel.Win32Exception || e is InvalidOperationException)
                    {
                        // Exited meanwhile, or belongs to another user.
                    }
                }
            }
            return found;
        }

        public static void Start(string exe)
        {
            Process.Start(new ProcessStartInfo(exe, "--marionette --remote-allow-system-access")
            {
                UseShellExecute = false,
                WorkingDirectory = Path.GetDirectoryName(exe),
            })?.Dispose();
        }
    }
}
