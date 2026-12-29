using System;
using System.Threading;
using System.Windows.Forms;

namespace YTSeeYou
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            // Two copies would fight over the same Tor Browser control port.
            using (var mutex = new Mutex(true, @"Local\YTSeeYou", out bool isFirst))
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                if (!isFirst)
                {
                    MessageBox.Show("โปรแกรม YTSeeYou เปิดอยู่แล้ว", "YTSeeYou",
                        MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                Application.Run(new MainForm());
            }
        }
    }
}
