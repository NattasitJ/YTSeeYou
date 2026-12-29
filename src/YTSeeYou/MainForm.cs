using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace YTSeeYou
{
    internal sealed class MainForm : Form
    {
        private const int MaxTabs = 30;

        private readonly TextBox _urls = new TextBox
        {
            Multiline = true, AcceptsReturn = true, ScrollBars = ScrollBars.Vertical, WordWrap = false,
            Dock = DockStyle.Fill,
        };
        private readonly NumericUpDown _tabs = new NumericUpDown
        {
            Minimum = 1, Maximum = MaxTabs, Value = 4, Width = 70, Anchor = AnchorStyles.Left,
        };
        private readonly TextBox _torPath = new TextBox { ReadOnly = true, Dock = DockStyle.Fill };
        private readonly Button _browse = new Button { Text = "เลือก...", AutoSize = true };
        private readonly Button _open = new Button { Text = "เปิดวิดีโอ", AutoSize = true, Padding = new Padding(16, 4, 16, 4) };
        private readonly Button _cancel = new Button { Text = "ยกเลิก", AutoSize = true, Enabled = false, Padding = new Padding(8, 4, 8, 4) };
        private readonly Label _status = new Label { AutoSize = true, MaximumSize = new Size(520, 0), Text = "พร้อมใช้งาน" };

        private readonly TorSession _session = new TorSession();
        private CancellationTokenSource _running;
        private bool _closing;

        public MainForm()
        {
            SuspendLayout();
            Text = "YTSeeYou - เปิด YouTube หลายแท็บผ่าน Tor";
            Font = new Font("Segoe UI", 10F);
            AutoScaleDimensions = new SizeF(96F, 96F);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(560, 380);
            MinimumSize = new Size(480, 380);
            StartPosition = FormStartPosition.CenterScreen;

            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16), ColumnCount = 1 };
            void Add(Control control, SizeType size, float height = 0)
            {
                layout.RowStyles.Add(new RowStyle(size, height));
                layout.Controls.Add(control);
            }

            Add(new Label { Text = "URL ของวิดีโอ YouTube (ใส่ได้หลายลิงก์ บรรทัดละ 1 ลิงก์)", AutoSize = true }, SizeType.AutoSize);
            Add(_urls, SizeType.Percent, 100);

            var tabRow = new FlowLayoutPanel { AutoSize = true, Margin = new Padding(0, 6, 0, 0) };
            tabRow.Controls.Add(new Label { Text = "จำนวนแท็บทั้งหมด", AutoSize = true, Anchor = AnchorStyles.Left });
            tabRow.Controls.Add(_tabs);
            tabRow.Controls.Add(new Label { Text = "ทุกแท็บปิดเสียงไว้ก่อน", AutoSize = true, Anchor = AnchorStyles.Left, ForeColor = SystemColors.GrayText });
            Add(tabRow, SizeType.AutoSize);

            Add(new Label { Text = "ตำแหน่ง Tor Browser", AutoSize = true, Margin = new Padding(3, 10, 3, 0) }, SizeType.AutoSize);
            var torRow = new TableLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, ColumnCount = 2, Margin = new Padding(0) };
            torRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            torRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            torRow.Controls.Add(_torPath, 0, 0);
            torRow.Controls.Add(_browse, 1, 0);
            Add(torRow, SizeType.AutoSize);

            var buttons = new FlowLayoutPanel { AutoSize = true, Margin = new Padding(0, 10, 0, 6) };
            buttons.Controls.Add(_open);
            buttons.Controls.Add(_cancel);
            Add(buttons, SizeType.AutoSize);
            Add(_status, SizeType.AutoSize);
            Controls.Add(layout);
            ResumeLayout(true);

            _browse.Click += (s, e) => BrowseForTor();
            _open.Click += async (s, e) => await OpenAsync();
            _cancel.Click += (s, e) => { _cancel.Enabled = false; _status.Text = "กำลังยกเลิก ..."; _running?.Cancel(); };

            string saved = Settings.LoadTorPath();
            _torPath.Text = (TorBrowserInstall.IsValid(saved) ? saved : TorBrowserInstall.Find()) ?? "";
            if (_torPath.Text.Length == 0) _status.Text = "ไม่พบ Tor Browser กรุณากด \"เลือก...\" เพื่อระบุตำแหน่ง";
        }

        private void BrowseForTor()
        {
            using (var dialog = new OpenFileDialog
            {
                Title = "เลือกไฟล์ firefox.exe ในโฟลเดอร์ Tor Browser\\Browser",
                Filter = "Tor Browser (firefox.exe)|firefox.exe",
            })
            {
                if (_torPath.Text.Length > 0) dialog.InitialDirectory = Path.GetDirectoryName(_torPath.Text);
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                if (!TorBrowserInstall.IsValid(dialog.FileName))
                {
                    ShowError("ไฟล์นี้ไม่ใช่ของ Tor Browser กรุณาเลือก firefox.exe ในโฟลเดอร์ Tor Browser\\Browser");
                    return;
                }
                _torPath.Text = dialog.FileName;
                Settings.SaveTorPath(dialog.FileName);
                _status.Text = "พร้อมใช้งาน";
            }
        }

        private async Task OpenAsync()
        {
            string exe = _torPath.Text;
            List<string> tabs;
            try
            {
                tabs = YouTubeUrl.Distribute(YouTubeUrl.ParseLines(_urls.Text), (int)_tabs.Value);
                if (!TorBrowserInstall.IsValid(exe))
                    throw new UserException("ไม่พบ Tor Browser กรุณากด \"เลือก...\" เพื่อระบุตำแหน่ง");
            }
            catch (UserException e)
            {
                ShowError(e.Message);
                return;
            }

            _running = new CancellationTokenSource();
            CancellationToken token = _running.Token;
            var progress = new Progress<string>(text => { if (_running != null) _status.Text = text; });
            SetBusy(true);
            string result;
            string error = null;
            try
            {
                await Task.Run(() => _session.OpenMutedTabs(exe, tabs, ((IProgress<string>)progress).Report, token));
                result = $"เปิดแล้ว {tabs.Count} แท็บ (ปิดเสียงทุกแท็บ) - คลิกไอคอนลำโพงบนแท็บเพื่อเปิดเสียง";
            }
            catch (OperationCanceledException)
            {
                result = "ยกเลิกแล้ว";
            }
            catch (Exception e)
            {
                result = "เปิดไม่สำเร็จ";
                error = e is UserException ? e.Message : "เกิดข้อผิดพลาด: " + e.Message;
            }

            _running.Dispose();
            _running = null;
            if (_closing)
            {
                Close();
                return;
            }
            SetBusy(false);
            _status.Text = result;
            if (error != null) ShowError(error);
        }

        private void SetBusy(bool busy)
        {
            _open.Enabled = _browse.Enabled = _urls.Enabled = _tabs.Enabled = !busy;
            _cancel.Enabled = busy;
        }

        private void ShowError(string message) =>
            MessageBox.Show(this, message, "YTSeeYou", MessageBoxButtons.OK, MessageBoxIcon.Warning);

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            base.OnFormClosing(e);
            if (e.Cancel) return;
            if (_running != null)
            {
                // Let the worker stop first; OpenAsync closes the window afterwards.
                e.Cancel = true;
                _closing = true;
                _running.Cancel();
                return;
            }
            _session.Dispose();
        }
    }
}
